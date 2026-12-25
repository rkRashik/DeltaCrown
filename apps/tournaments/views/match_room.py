"""
Phase 9.3 Match Lobby Rebuild.

This module provides a clean room implementation for the participant match lobby:
- Valorant pipeline: coin toss -> map veto -> lobby setup -> live -> result
- eFootball pipeline: direct ready -> lobby setup -> live -> result

The implementation keeps existing URL/view class names stable while replacing the
legacy multi-mode workflow internals.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
import json
import logging
import random
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_protect
from django.views.generic import DetailView

from apps.common.media import origin
from apps.tournaments.models import Match, MatchResultSubmission
from apps.tournaments.models.dispute import DisputeRecord
from apps.tournaments.services.match_lobby_service import (
    LOBBY_OPENS_BEFORE_MINUTES,
    public_lobby_info,
    resolve_participant_lobby_access,
)
from apps.tournaments.services.lobby_policy_profile import (
    apply_lobby_policy_capabilities,
    clamp_lobby_round_overrides,
    resolve_lobby_game_profile,
)

logger = logging.getLogger(__name__)

WORKFLOW_KEY = "match_lobby_workflow"
LEGACY_WORKFLOW_KEY = "premium_lobby_workflow"

PHASES = {
    "coin_toss",
    "phase1",
    "lobby_setup",
    "live",
    "results",
    "completed",
}
PHASE_FALLBACK_ORDER = ["coin_toss", "phase1", "lobby_setup", "live", "results", "completed"]

PIPELINE_OVERRIDES = {
    "valorant": "veto",
    "efootball": "direct",
}

# Map pool resolution lives in apps.games.services.config_resolver — the single
# canonical read path. Any tournament-level override (MapPoolEntry rows the
# organizer configures in TOC settings) takes precedence over the game-level
# default (GameMapPool rows). The legacy hardcoded dict is the emergency
# fallback inside the resolver — NOT here.

DEFAULT_CREDENTIAL_SCHEMA = [
    {"key": "lobby_code", "label": "Lobby Code", "kind": "text", "required": True},
    {"key": "password", "label": "Password", "kind": "text", "required": False},
    {"key": "map", "label": "Map", "kind": "text", "required": False},
    {"key": "server", "label": "Server", "kind": "text", "required": False},
    {"key": "game_mode", "label": "Game Mode", "kind": "text", "required": False},
    {"key": "notes", "label": "Notes", "kind": "textarea", "required": False},
]

EFOOTBALL_CREDENTIAL_SCHEMA = [
    {"key": "lobby_code", "label": "Room Number", "kind": "text", "required": True},
    {"key": "password", "label": "Password", "kind": "text", "required": False},
]


def _get_credential_schema_for_game(game_slug: str) -> list:
    """Return credential schema from DB (GameTournamentConfig → GamePipelineTemplate), falling back to legacy dicts."""
    try:
        # Prefer GameTournamentConfig.credential_schema (authoritative per-game setting)
        from apps.games.models.tournament_config import GameTournamentConfig
        cfg = GameTournamentConfig.objects.filter(game__slug=game_slug).first()
        if cfg and cfg.credential_schema:
            return cfg.credential_schema
    except Exception:
        pass
    try:
        from apps.games.models.pipeline_template import GamePipelineTemplate
        tpl = GamePipelineTemplate.get_default_for_slug(game_slug)
        if tpl and tpl.credential_schema:
            return tpl.credential_schema
    except Exception:
        pass
    if game_slug == "efootball":
        return EFOOTBALL_CREDENTIAL_SCHEMA
    return DEFAULT_CREDENTIAL_SCHEMA

PRESENCE_STALE_SECONDS = 45

TOURNAMENT_PLATFORM_LABELS = {
    "pc": "PC",
    "mobile": "Mobile",
    "ps5": "PlayStation 5",
    "xbox": "Xbox Series X/S",
    "switch": "Nintendo Switch",
}

TOURNAMENT_MODE_LABELS = {
    "online": "Online",
    "lan": "LAN",
    "hybrid": "Hybrid",
}

MATCH_CONFIGURATION_SCHEMAS = {
    "efootball": [
        ("match_type", "Match Type"),
        ("match_time", "Match Time"),
        ("injuries", "Injuries"),
        ("extra_time", "Extra Time"),
        ("penalties", "Penalties"),
        ("substitutions", "Substitutions"),
        ("condition_home", "Condition (Home)"),
        ("condition_away", "Condition (Away)"),
    ],
    "valorant": [
        ("mode", "Mode"),
        ("cheats", "Cheats"),
        ("tournament_mode", "Tournament Mode"),
        ("overtime_win_by_two", "Overtime Win by Two"),
        ("server_region", "Server Region"),
    ],
}

MATCH_CONFIGURATION_SCHEMA_SIGNAL_KEYS = {
    "efootball": {
        "match_type",
        "match_time",
        "injuries",
        "substitutions",
        "condition_home",
        "condition_away",
    },
    "valorant": {
        "mode",
        "cheats",
        "tournament_mode",
        "overtime_win_by_two",
        "server_region",
    },
}

MATCH_CONFIGURATION_META_KEYS = {
    "game_key",
    "schema_version",
    "values",
    "fields",
    "veto_sequence",
}

def _is_truthy(value: Any) -> bool:
    token = str(value or "").strip().lower()
    return token in {"1", "true", "yes", "y", "on"}


def _safe_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    return {}


def _safe_list(value: Any) -> List[Any]:
    if isinstance(value, list):
        return list(value)
    return []


def _safe_string_list(value: Any) -> List[str]:
    result: List[str] = []
    for item in _safe_list(value):
        text = str(item or "").strip()
        if text:
            result.append(text)
    return result


def _coerce_optional_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    token = str(value).strip().lower()
    if token in {"1", "true", "yes", "y", "on"}:
        return True
    if token in {"0", "false", "no", "n", "off", ""}:
        return False
    return None


def _draws_allowed_for_match(match: Match) -> bool:
    """Resolve whether a tied completed score can be finalized as draw."""
    try:
        from apps.tournaments.services.match_service import MatchService

        return bool(MatchService.draws_allowed_for_match(match))
    except Exception:
        pass

    tournament = getattr(match, "tournament", None)
    if tournament is None:
        return False

    format_token = str(getattr(tournament, "format", "") or "").strip().lower()
    DRAW_FORMATS = {"round_robin", "group_playoff", "group_stage", "league"}
    if format_token in DRAW_FORMATS:
        return True

    return False


def _coerce_positive_int(value: Any) -> Optional[int]:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _setting_value(settings: Dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key not in settings:
            continue
        value = settings.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return value
    return None


def _format_match_format(raw_format: str, best_of: int) -> str:
    token = str(raw_format or "").strip().upper()
    display_map = {
        "BO1": "Bo1",
        "BO3": "Bo3",
        "BO5": "Bo5",
        "BO7": "Bo7",
        "RR": "Round Robin",
        "ROUND_ROBIN": "Round Robin",
        "FFA": "Free For All",
        "SINGLE": "Single Match",
        "SERIES": "Series",
    }

    if token in display_map:
        return display_map[token]

    if token.startswith("BO") and token[2:].isdigit():
        return f"Bo{int(token[2:])}"

    if best_of > 0:
        return f"Bo{best_of}"

    return "Standard"


def _format_match_duration(match_settings: Dict[str, Any], *, fallback_minutes: Optional[int]) -> str:
    half_length = _coerce_positive_int(
        _setting_value(
            match_settings,
            "half_length",
            "half_length_minutes",
            "minutes_per_half",
        )
    )
    if half_length:
        return f"{half_length} min per half"

    duration = _coerce_positive_int(
        _setting_value(
            match_settings,
            "match_duration_minutes",
            "duration_minutes",
            "match_time_minutes",
            "time_limit_minutes",
        )
    )
    if not duration:
        duration = fallback_minutes

    if duration:
        return f"{duration} min total"

    return ""


def _tournament_platform_label(tournament: Any) -> str:
    display = ""
    getter = getattr(tournament, "get_platform_display", None)
    if callable(getter):
        try:
            display = str(getter() or "").strip()
        except Exception:
            display = ""

    if display:
        return display

    token = str(getattr(tournament, "platform", "") or "").strip().lower()
    if not token:
        return "Any"
    return TOURNAMENT_PLATFORM_LABELS.get(token, token.replace("_", " ").title())


def _tournament_mode_label(tournament: Any) -> str:
    display = ""
    getter = getattr(tournament, "get_mode_display", None)
    if callable(getter):
        try:
            display = str(getter() or "").strip()
        except Exception:
            display = ""

    if display:
        return display

    token = str(getattr(tournament, "mode", "") or "").strip().lower()
    if not token:
        return "Standard"
    return TOURNAMENT_MODE_LABELS.get(token, token.replace("_", " ").title())


def _build_check_in_rule_text(match: Match, check_in_window: Dict[str, Any]) -> str:
    if not bool(check_in_window.get("required")):
        return "Not required"

    p1_text = "P1 ready" if bool(match.participant1_checked_in) else "P1 pending"
    p2_text = "P2 ready" if bool(match.participant2_checked_in) else "P2 pending"
    return f"{p1_text} / {p2_text}"


def _canonical_match_configuration_game_key(value: Any) -> str:
    """Resolve a raw game token to a canonical slug using the game registry.

    Falls back to simple lowercase for unknown tokens.
    """
    token = str(value or "").strip().lower()
    if not token:
        return ""
    try:
        from apps.games.services.game_service import GameService
        return GameService.normalize_slug(token)
    except Exception:
        # Minimal legacy fallback if registry unavailable
        if "efootball" in token or token == "pes":
            return "efootball"
        if "valorant" in token:
            return "valorant"
        return token


def _dynamic_match_configuration_values(
    match_settings: Dict[str, Any],
    *,
    runtime_game_key: str,
    runtime_game_slug: str,
) -> Tuple[str, Dict[str, Any]]:
    schema_key = _canonical_match_configuration_game_key(
        _setting_value(match_settings, "game_key", "game", "game_slug")
        or runtime_game_key
        or runtime_game_slug
    )

    values = _safe_dict(match_settings.get("values"))
    if not values:
        values = _safe_dict(match_settings.get("fields"))
    if not values:
        values = {
            key: value
            for key, value in match_settings.items()
            if key not in MATCH_CONFIGURATION_META_KEYS
        }

    return schema_key, values


def _format_dynamic_match_configuration_value(field_key: str, value: Any) -> str:
    if value is None:
        return ""

    if isinstance(value, bool):
        return "Enabled" if value else "Disabled"

    if isinstance(value, (list, tuple)):
        text_list = [str(item).strip() for item in value if str(item).strip()]
        return ", ".join(text_list)

    text = str(value).strip()
    if not text:
        return ""

    if field_key == "match_time":
        minutes = _coerce_positive_int(text)
        if minutes:
            return f"{minutes} min"

    return text


def _build_dynamic_match_configuration_rules(
    match_settings: Dict[str, Any],
    *,
    runtime_game_key: str,
    runtime_game_slug: str,
) -> List[Dict[str, str]]:
    schema_key, values = _dynamic_match_configuration_values(
        match_settings,
        runtime_game_key=runtime_game_key,
        runtime_game_slug=runtime_game_slug,
    )
    schema = MATCH_CONFIGURATION_SCHEMAS.get(schema_key, [])
    if not schema or not values:
        return []

    signal_keys = MATCH_CONFIGURATION_SCHEMA_SIGNAL_KEYS.get(schema_key, set())
    has_schema_signal = any(key in values for key in signal_keys)
    if not has_schema_signal:
        return []

    cards: List[Dict[str, str]] = []
    for field_key, label in schema:
        if field_key not in values:
            continue
        formatted = _format_dynamic_match_configuration_value(field_key, values.get(field_key))
        if not formatted:
            continue
        cards.append({"title": label, "value": formatted})

    return cards


def _build_match_rules(match: Match, runtime: Dict[str, Any]) -> List[Dict[str, str]]:
    tournament = match.tournament
    game_key = str(runtime.get("pipeline_game_key") or runtime.get("game_slug") or "").lower()
    is_efootball = game_key == "efootball"

    phase_mode = str(runtime.get("phase_mode") or "").lower()
    best_of = int(runtime.get("best_of") or getattr(match, "best_of", 1) or 1)
    map_pool = _safe_string_list(runtime.get("map_pool"))
    check_in_window = _safe_dict(runtime.get("check_in_window"))
    evidence_required = bool(
        _safe_dict(_safe_dict(runtime.get("policy")).get("effective")).get("require_match_evidence")
    )

    tournament_match_settings = _safe_dict(getattr(tournament, "match_settings", {}))
    match_settings: Dict[str, Any] = dict(tournament_match_settings)
    default_match_format = ""
    try:
        cfg = tournament.game_match_config
    except Exception:
        cfg = None

    if cfg:
        if not match_settings:
            match_settings = _safe_dict(getattr(cfg, "match_settings", {}))
        default_match_format = str(getattr(cfg, "default_match_format", "") or "").strip()

    dynamic_rules = _build_dynamic_match_configuration_rules(
        match_settings,
        runtime_game_key=game_key,
        runtime_game_slug=str(runtime.get("game_slug") or ""),
    )
    if dynamic_rules:
        dynamic_rules.append(
            {
                "title": "Result Evidence",
                "value": "Required (image upload)" if evidence_required else "Optional",
            }
        )
        return dynamic_rules

    fallback_duration = None
    allow_draws = None
    overtime_enabled = None
    try:
        game_tournament_cfg = getattr(getattr(tournament, "game", None), "tournament_config", None)
    except Exception:
        game_tournament_cfg = None

    if game_tournament_cfg:
        fallback_duration = _coerce_positive_int(getattr(game_tournament_cfg, "default_match_duration_minutes", None))
        allow_draws = _coerce_optional_bool(getattr(game_tournament_cfg, "allow_draws", None))
        overtime_enabled = _coerce_optional_bool(getattr(game_tournament_cfg, "overtime_enabled", None))

    match_duration = _format_match_duration(match_settings, fallback_minutes=fallback_duration)
    extra_time = _coerce_optional_bool(
        _setting_value(
            match_settings,
            "extra_time",
            "extra_time_enabled",
            "allow_extra_time",
        )
    )
    penalties = _coerce_optional_bool(
        _setting_value(
            match_settings,
            "penalties",
            "penalty_shootout",
            "penalty_shootouts",
            "allow_penalties",
        )
    )
    draws_allowed = _coerce_optional_bool(
        _setting_value(
            match_settings,
            "allow_draws",
            "draw_allowed",
            "draws_allowed",
        )
    )
    if draws_allowed is None:
        draws_allowed = allow_draws

    if extra_time is None:
        extra_time = _coerce_optional_bool(
            _setting_value(
                match_settings,
                "overtime",
                "overtime_enabled",
                "allow_overtime",
            )
        )
    if extra_time is None:
        extra_time = overtime_enabled

    cards: List[Dict[str, str]] = []

    def _append_rule(title: str, value: Any) -> None:
        text = str(value or "").strip()
        if not text:
            return
        cards.append({"title": title, "value": text})

    pipeline_label = "Direct Setup" if phase_mode == "direct" else "Coin Toss -> Veto -> Lobby"
    _append_rule("Pipeline", pipeline_label)
    _append_rule("Match Format", _format_match_format(default_match_format, best_of))
    _append_rule("Check-In", _build_check_in_rule_text(match, check_in_window))
    _append_rule("Result Evidence", "Required (image upload)" if evidence_required else "Optional")

    if is_efootball:
        _append_rule("Platform", _tournament_platform_label(tournament))
        _append_rule("Tournament Mode", _tournament_mode_label(tournament))
        if match_duration:
            _append_rule("Match Time", match_duration)
        if extra_time is not None:
            _append_rule("Extra Time", "Enabled" if extra_time else "Disabled")
        if penalties is not None:
            _append_rule("Penalties", "Enabled" if penalties else "Disabled")
        if draws_allowed is not None:
            _append_rule("Draws", "Allowed" if draws_allowed else "Not Allowed")
    else:
        _append_rule("Map Pool", ", ".join(map_pool) if map_pool else "Managed in lobby")
        if match_duration:
            _append_rule("Match Time", match_duration)

    if match.scheduled_time:
        try:
            scheduled_label = timezone.localtime(match.scheduled_time).strftime("%b %d, %I:%M %p")
        except Exception:
            scheduled_label = match.scheduled_time.isoformat()
    else:
        scheduled_label = "TBD"
    _append_rule("Scheduled", scheduled_label)

    return cards


def _blind_mask_submission(submission: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "submission_id": submission.get("submission_id"),
        "status": submission.get("status"),
        "submitted_at": submission.get("submitted_at"),
        "blind_masked": True,
    }


def _mask_result_submissions_for_view(
    *,
    submissions: Dict[str, Any],
    access: Dict[str, Any],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    normalized_submissions: Dict[str, Optional[Dict[str, Any]]] = {
        "1": _safe_dict(submissions.get("1")) if isinstance(submissions.get("1"), dict) else None,
        "2": _safe_dict(submissions.get("2")) if isinstance(submissions.get("2"), dict) else None,
    }

    is_admin_view = bool(access.get("admin_mode"))
    viewer_side = access.get("user_side") if access.get("user_side") in (1, 2) else None
    both_submitted = isinstance(normalized_submissions.get("1"), dict) and isinstance(normalized_submissions.get("2"), dict)

    masked: Dict[str, Any] = {"1": None, "2": None}

    for side_key in ("1", "2"):
        row = normalized_submissions.get(side_key)
        if not isinstance(row, dict):
            masked[side_key] = None
            continue

        try:
            side_value = int(side_key)
        except (TypeError, ValueError):
            side_value = None

        row_visible = bool(is_admin_view or (viewer_side and viewer_side == side_value))
        masked[side_key] = _safe_dict(row) if row_visible else _blind_mask_submission(row)

    viewer_submission = normalized_submissions.get(str(viewer_side)) if viewer_side in (1, 2) else None
    visibility = {
        "blind_enabled": True,
        "viewer_side": viewer_side,
        "viewer_submitted": bool(isinstance(viewer_submission, dict)),
        "both_submitted": bool(both_submitted),
        "opponent_revealed": bool(is_admin_view),
    }

    return masked, visibility


def _credential_schema_for_game(*, game_key: str, game_slug: str, phase_mode: str) -> List[Dict[str, Any]]:
    if game_key == "efootball" or game_slug == "efootball":
        return deepcopy(EFOOTBALL_CREDENTIAL_SCHEMA)

    if phase_mode == "direct" and game_key in {"eafc", "fc", "fifa"}:
        return deepcopy(EFOOTBALL_CREDENTIAL_SCHEMA)

    return deepcopy(DEFAULT_CREDENTIAL_SCHEMA)


def _credential_schema_keys(schema: Any) -> List[str]:
    keys: List[str] = []
    for row in _safe_list(schema):
        key = str(_safe_dict(row).get("key") or "").strip()
        if key and key not in keys:
            keys.append(key)
    if keys:
        return keys
    return [row["key"] for row in DEFAULT_CREDENTIAL_SCHEMA]


def _coerce_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    token = str(value).strip().lower()
    if token in {"1", "true", "yes", "y", "on"}:
        return True
    if token in {"0", "false", "no", "n", "off", ""}:
        return False
    return bool(default)


def _deep_merge_dict(base: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    for key, value in incoming.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge_dict(base[key], value)
        else:
            base[key] = value
    return base


def _default_veto_sequence(best_of: int) -> List[Dict[str, Any]]:
    """Hardcoded fallback used when no ``VetoConfiguration`` exists for the game.

    Kept as a defensive last resort so existing tournaments without seeded
    veto configs keep working. New game support should add a
    ``VetoConfiguration`` row rather than extending this function.
    """
    if best_of >= 3:
        return [
            {"side": 1, "action": "ban"},
            {"side": 2, "action": "ban"},
            {"side": 1, "action": "pick"},
            {"side": 2, "action": "pick"},
            {"side": 1, "action": "ban"},
            {"side": 2, "action": "ban"},
        ]
    return [
        {"side": 1, "action": "ban"},
        {"side": 2, "action": "ban"},
        {"side": 1, "action": "ban"},
        {"side": 2, "action": "ban"},
        {"side": 1, "action": "pick"},
    ]


# Default veto step timer (seconds). Overridden per-game via VetoConfiguration.
VETO_DEFAULT_STEP_SECONDS = 30


# ─── P2.C — BO3/BO5 series progression helpers ─────────────────────────────
# These read/write ``match.game_scores`` (the canonical per-game record) and
# project a ``workflow.series`` view for client consumption. The workflow
# series block is a *derived* read-model — its single source of truth is
# ``match.game_scores`` so OCR cross-validation (P3) can record per-game
# evidence against the same canonical structure.

def _wins_needed_for(best_of: int) -> int:
    """Threshold per BO format. BO1=1, BO3=2, BO5=3, etc."""
    try:
        bo = int(best_of or 1)
    except (TypeError, ValueError):
        bo = 1
    if bo < 1:
        bo = 1
    return (bo // 2) + 1


def _compute_series_view(match: Match, workflow: Dict[str, Any]) -> Dict[str, Any]:
    """Project a series view from ``match.game_scores``.

    Returns a dict shaped for the FE renderer + the workflow snapshot:
        {best_of, wins_needed, p1_wins, p2_wins,
         current_game, current_map, next_map, games[], is_complete,
         series_winner_slot}

    ``games`` is the raw per-game list as stored on Match. ``current_map`` is
    what game ``current_game`` is being played on (or just finished if the
    series is complete). ``next_map`` is what game N+1 will use — drawn from
    ``workflow.veto.picks`` first, then the first remaining unbanned map.
    """
    best_of = int(getattr(match, "best_of", 1) or 1)
    wins_needed = _wins_needed_for(best_of)
    games = list(getattr(match, "game_scores", None) or [])
    if not isinstance(games, list):
        games = []
    p1_wins = sum(1 for g in games if isinstance(g, dict) and g.get("winner_slot") == 1)
    p2_wins = sum(1 for g in games if isinstance(g, dict) and g.get("winner_slot") == 2)
    is_complete = p1_wins >= wins_needed or p2_wins >= wins_needed
    series_winner_slot = None
    if p1_wins >= wins_needed:
        series_winner_slot = 1
    elif p2_wins >= wins_needed:
        series_winner_slot = 2

    current_game = len(games) + 1 if not is_complete else len(games)

    # Map binding — picks list from veto first, then remaining pool.
    veto = workflow.get("veto") if isinstance(workflow.get("veto"), dict) else {}
    picks: List[str] = [str(m) for m in (veto.get("picks") or []) if str(m or "").strip()]
    pool: List[str] = [str(m) for m in (veto.get("pool") or []) if str(m or "").strip()]
    bans = set(str(m) for m in (veto.get("bans") or []))

    def _map_for_game(game_idx_1based: int) -> str:
        """Game 1 → picks[0], game 2 → picks[1], … fallback to first remaining."""
        if game_idx_1based >= 1 and game_idx_1based - 1 < len(picks):
            return picks[game_idx_1based - 1]
        used = set(picks) | bans | {str(g.get("map") or "") for g in games if isinstance(g, dict)}
        remaining = [m for m in pool if m and m not in used]
        if remaining:
            return remaining[0]
        # Last resort: whatever credentials currently carry, or empty.
        creds = workflow.get("credentials") or {}
        return str(creds.get("map") or "")

    if is_complete and games:
        current_map = str(games[-1].get("map") or "") if isinstance(games[-1], dict) else ""
        next_map = ""
    else:
        current_map = _map_for_game(current_game)
        next_map = _map_for_game(current_game + 1) if not is_complete else ""

    return {
        "best_of": best_of,
        "wins_needed": wins_needed,
        "p1_wins": p1_wins,
        "p2_wins": p2_wins,
        "current_game": current_game,
        "current_map": current_map,
        "next_map": next_map,
        "games": games,
        "is_complete": is_complete,
        "series_winner_slot": series_winner_slot,
    }


def _record_series_game(
    match: Match,
    workflow: Dict[str, Any],
    *,
    p1_score: int,
    p2_score: int,
    winner_slot: int,
) -> Dict[str, Any]:
    """Append a per-game result to ``match.game_scores`` and return the
    refreshed series view. Caller is responsible for ``match.save()``.

    Records the map alongside the score so OCR / dispute review (P3) can
    cross-reference evidence to a specific game in the series.
    """
    games_raw = getattr(match, "game_scores", None) or []
    if not isinstance(games_raw, list):
        games_raw = []
    games = list(games_raw)
    next_game_number = len(games) + 1
    series_view_before = _compute_series_view(match, workflow)
    current_map = series_view_before.get("current_map") or ""

    games.append({
        "game": next_game_number,
        "p1": int(p1_score),
        "p2": int(p2_score),
        "winner_slot": int(winner_slot),
        "map": str(current_map),
        "recorded_at": timezone.now().isoformat(),
    })
    match.game_scores = games
    return _compute_series_view(match, workflow)


def _reset_workflow_for_next_game(workflow: Dict[str, Any], series_view: Dict[str, Any]) -> None:
    """Mutate ``workflow`` in place to start the next game in a series.

    - Clears ``result_submissions`` for both sides (new submissions per game).
    - Sets ``credentials.map`` to the next map from the series view.
    - Resets ``phase`` to ``lobby_setup`` so participants re-share lobby code.
    - Sets ``result_status`` back to ``pending``.

    Does NOT touch ``match.state`` — the caller decides whether the overall
    match remains LIVE (series continuing) or transitions.
    """
    workflow["result_submissions"] = {"1": None, "2": None}
    workflow["result_status"] = "pending"
    next_map = str(series_view.get("current_map") or "")
    creds = workflow.get("credentials") if isinstance(workflow.get("credentials"), dict) else {}
    creds["map"] = next_map
    workflow["credentials"] = creds
    if "lobby_setup" in (workflow.get("phase_order") or []):
        workflow["phase"] = "lobby_setup"
    workflow["final_result"] = None


def _resolve_veto_template(match: Match, best_of: int) -> Tuple[List[Dict[str, Any]], int, bool]:
    """Return ``(sequence, time_per_action_seconds, auto_random_on_timeout)``.

    Resolution order:
      1. Active ``VetoConfiguration`` for the match's game (domain="map") provides the sequence.
      2. Per-tournament TOC Lobby Settings (``config['lobby']``) override timing/auto-pick:
         ``map_veto_seconds`` → time_per_action_seconds
         ``map_veto_auto_pick`` → auto_random_on_timeout
      3. Hardcoded ``_default_veto_sequence(best_of)`` fallback with defaults.

    The VetoConfiguration ``sequence`` may use a per-step ``count`` to compress
    "side A bans 2" into one entry — we expand it to one workflow step per
    ban/pick because the workflow tracker (``step`` index, ``last_action``) is
    one-action-per-index.
    """
    game = getattr(getattr(match, "tournament", None), "game", None)
    sequence: Optional[List[Dict[str, Any]]] = None
    time_default = VETO_DEFAULT_STEP_SECONDS
    auto_default = True

    if game is not None:
        try:
            from apps.games.models.rules import VetoConfiguration
            cfg = (
                VetoConfiguration.objects
                .filter(game=game, domain="map", is_active=True)
                .order_by("-updated_at")
                .first()
            )
            if cfg and isinstance(cfg.sequence, list) and cfg.sequence:
                expanded: List[Dict[str, Any]] = []
                for raw_step in cfg.sequence:
                    if not isinstance(raw_step, dict):
                        continue
                    action = str(raw_step.get("action") or "ban").strip().lower()
                    if action not in {"ban", "pick"}:
                        continue
                    team = str(raw_step.get("team") or "A").strip().upper()
                    side = 1 if team in {"A", "1"} else 2
                    try:
                        count = max(1, int(raw_step.get("count") or 1))
                    except (TypeError, ValueError):
                        count = 1
                    for _ in range(count):
                        expanded.append({"side": side, "action": action})
                if expanded:
                    sequence = expanded
                    time_default = int(cfg.time_per_action_seconds or VETO_DEFAULT_STEP_SECONDS)
                    auto_default = bool(cfg.auto_random_on_timeout)
        except Exception as exc:
            logger.warning("veto template resolution failed match=%s err=%s",
                           getattr(match, "id", None), exc)

    if sequence is None:
        sequence = _default_veto_sequence(best_of)

    # Tournament-level overrides from TOC Lobby Settings.
    try:
        tournament = getattr(match, "tournament", None)
        t_config = getattr(tournament, "config", None) if tournament else None
        if isinstance(t_config, dict):
            lobby_cfg = t_config.get("lobby") if isinstance(t_config.get("lobby"), dict) else {}
            if "map_veto_seconds" in lobby_cfg:
                try:
                    override_seconds = int(lobby_cfg["map_veto_seconds"])
                    if override_seconds > 0:
                        time_default = override_seconds
                except (TypeError, ValueError):
                    pass
            if "map_veto_auto_pick" in lobby_cfg:
                auto_default = bool(lobby_cfg["map_veto_auto_pick"])
    except Exception:
        pass

    return sequence, time_default, auto_default


def _veto_step_expires_at(veto: Dict[str, Any]) -> Optional[str]:
    """Compute ``step_expires_at`` ISO timestamp for the *current* veto step.

    Returns None when the sequence is complete (no further step to time out)
    or when timeout fallback is disabled. Called whenever the veto step
    advances so the sweeper can detect inactivity without scanning sequence
    state itself.
    """
    sequence = veto.get("sequence") or []
    try:
        step = int(veto.get("step") or 0)
    except (TypeError, ValueError):
        step = 0
    if step >= len(sequence):
        return None
    if not bool(veto.get("auto_random_on_timeout", True)):
        return None
    try:
        seconds = int(veto.get("time_per_action_seconds") or VETO_DEFAULT_STEP_SECONDS)
    except (TypeError, ValueError):
        seconds = VETO_DEFAULT_STEP_SECONDS
    if seconds <= 0:
        return None
    return (timezone.now() + timedelta(seconds=seconds)).isoformat()


def _normalize_round_overrides(raw_overrides: Any) -> Dict[str, Dict[str, bool]]:
    if not isinstance(raw_overrides, dict):
        return {}

    normalized: Dict[str, Dict[str, bool]] = {}
    for raw_round, raw_payload in raw_overrides.items():
        round_key = str(raw_round or "").strip()
        if not round_key:
            continue

        if round_key != "*":
            try:
                if int(round_key) < 1:
                    continue
            except (TypeError, ValueError):
                continue

        payload = _safe_dict(raw_payload)
        if not payload:
            continue

        row: Dict[str, bool] = {}
        for field in ("require_check_in", "require_coin_toss", "require_map_veto"):
            if field in payload:
                row[field] = _coerce_bool(payload.get(field), default=False)

        if row:
            normalized[round_key] = row

    return normalized


def _player_stats_mode(tournament) -> str:
    """off / optional / required: full-time stats players add when they report a result (TCR-19, football only)."""
    try:
        from apps.tournaments.services import competition_display, tournament_stats
        if tournament is not None and tournament_stats.is_football(tournament):
            return competition_display.stats_settings(tournament)["player_stats"]
    except Exception:
        logger.exception("player stats mode failed for tournament %s", getattr(tournament, "pk", None))
    return "off"


def _player_stats_from_payload(raw: Any) -> Optional[Dict[str, Dict[str, int]]]:
    """Validate ``{mine: {...}, theirs: {...}}`` (a JSON string in multipart posts) with the screenshot reader's limits."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except json.JSONDecodeError:
            return None
    if not isinstance(raw, dict):
        return None
    from apps.tournaments.services.sports_screenshot_service import _validate_side_stats
    out = {}
    for key in ("mine", "theirs"):
        side = _validate_side_stats(raw.get(key))
        side.pop("penalties", None)  # the shoot-out is part of the result, not a stat
        side.pop("pass_accuracy_pct", None)  # recomputed from the pass counts
        out[key] = side
    return out if (out["mine"] or out["theirs"]) else None


def _merge_player_stats(lobby_info: Dict[str, Any], side: int, stats: Dict[str, Dict[str, int]], user_id) -> None:
    """Add a player's full-time stats to ``lobby_info['football_stats']``. Stats an organizer entered are never
    touched; between players the first report wins each value, and the organizer corrects them in the TOC."""
    current = lobby_info.get("football_stats")
    fs = dict(current) if isinstance(current, dict) else {}
    if fs and fs.get("source") != "player":
        return
    for slot, part in ((side, stats.get("mine") or {}), (3 - side, stats.get("theirs") or {})):
        team = dict(fs.get(f"team{slot}") or {})
        for key, value in part.items():
            team.setdefault(key, value)
        attempted, completed = team.get("passes_attempted"), team.get("passes_completed")
        if attempted and completed is not None and completed <= attempted:
            team["pass_accuracy_pct"] = round(completed * 100 / attempted)
        fs[f"team{slot}"] = team
    fs.setdefault("decided_by", "ft")
    fs.update({"source": "player", "updated_at": timezone.now().isoformat(), "updated_by": user_id})
    lobby_info["football_stats"] = fs


def _resolve_lobby_policy(match: Match) -> Dict[str, Any]:
    tournament = match.tournament
    game_profile = resolve_lobby_game_profile(getattr(tournament, "game", None))

    config = tournament.config if isinstance(getattr(tournament, "config", None), dict) else {}
    checkin_cfg = config.get("checkin") if isinstance(config.get("checkin"), dict) else {}
    raw_policy = config.get("lobby_policy") if isinstance(config.get("lobby_policy"), dict) else {}

    defaults = {
        "require_check_in": _coerce_bool(getattr(tournament, "enable_check_in", False), default=False),
        "require_coin_toss": bool(game_profile.get("default_require_coin_toss", True)),
        "require_map_veto": bool(game_profile.get("default_require_map_veto", True)),
        "require_match_evidence": False,
    }

    base = apply_lobby_policy_capabilities(
        {
            "require_check_in": _coerce_bool(raw_policy.get("require_check_in"), defaults["require_check_in"]),
            "require_coin_toss": _coerce_bool(raw_policy.get("require_coin_toss"), defaults["require_coin_toss"]),
            "require_map_veto": _coerce_bool(raw_policy.get("require_map_veto"), defaults["require_map_veto"]),
        },
        game_profile,
    )
    base["require_match_evidence"] = _coerce_bool(
        raw_policy.get("require_match_evidence"),
        defaults["require_match_evidence"],
    )

    round_overrides = clamp_lobby_round_overrides(
        _normalize_round_overrides(raw_policy.get("per_round_overrides", {})),
        game_profile,
    )
    per_round = _coerce_bool(raw_policy.get("require_check_in_per_round"), _coerce_bool(checkin_cfg.get("per_round"), False))

    effective = dict(base)
    wildcard = _safe_dict(round_overrides.get("*"))
    exact = _safe_dict(round_overrides.get(str(getattr(match, "round_number", 1))))
    if wildcard:
        effective.update({k: bool(v) for k, v in wildcard.items()})
    if exact:
        effective.update({k: bool(v) for k, v in exact.items()})

    if per_round:
        effective["require_check_in"] = True

    # Base toggles are authoritative disables.
    if not bool(base.get("require_coin_toss")):
        effective["require_coin_toss"] = False
    if not bool(base.get("require_map_veto")):
        effective["require_map_veto"] = False
    effective["require_match_evidence"] = bool(base.get("require_match_evidence"))

    effective = apply_lobby_policy_capabilities(effective, game_profile)
    effective["require_match_evidence"] = bool(base.get("require_match_evidence"))

    return {
        "base": base,
        "effective": effective,
        "player_stats": _player_stats_mode(tournament),
        "check_in_per_round": per_round,
        "round_overrides": round_overrides,
        "capabilities": {
            "phase_mode": str(game_profile.get("phase_mode") or "veto"),
            "supports_coin_toss": bool(game_profile.get("supports_coin_toss", True)),
            "supports_map_veto": bool(game_profile.get("supports_map_veto", True)),
            "canonical_game_key": str(game_profile.get("canonical_game_key") or ""),
            "reference": str(game_profile.get("reference") or ""),
        },
    }


def _resolve_phase_mode(match: Match, game_profile: Dict[str, Any]) -> str:
    """Pick the phase pipeline (``veto`` / ``draft`` / ``direct``) for this match.

    Resolution order (P2.D — pluggable):
      1. ``GameMatchPipeline`` for the match's game: ``require_map_veto`` → veto;
         archetype ``moba`` → draft; otherwise → direct. This is the canonical
         per-game config — adding a new game means seeding a pipeline row.
      2. Legacy ``PIPELINE_OVERRIDES`` dict (deprecated). Kept so existing
         tournaments for games without a seeded pipeline keep working. Logs an
         INFO line so the gap is visible in monitoring.
      3. ``game_profile.phase_mode`` from lobby_policy_profile (last fallback).
    """
    game = getattr(getattr(match, "tournament", None), "game", None)
    if game is not None:
        try:
            pipeline = getattr(game, "match_pipeline", None)
            if pipeline is not None:
                if bool(getattr(pipeline, "require_map_veto", False)):
                    return "veto"
                arch = ""
                try:
                    arch = str(pipeline.resolved_archetype() or "").lower()
                except Exception:
                    arch = str(getattr(pipeline, "archetype", "") or "").lower()
                if arch == "moba":
                    return "draft"
                # Sports / duel_1v1 / battle_royale / tactical_fps without veto
                # all enter the direct flow at the workflow level (BR has its
                # own lobby pipeline elsewhere).
                return "direct"
        except Exception as exc:
            logger.warning("phase mode resolution via GameMatchPipeline failed "
                           "match=%s err=%s", getattr(match, "id", None), exc)

    canonical_key = str(game_profile.get("canonical_game_key") or "")
    if canonical_key in PIPELINE_OVERRIDES:
        logger.info("phase mode using LEGACY PIPELINE_OVERRIDES fallback for "
                    "canonical_game_key=%s — seed GameMatchPipeline to remove",
                    canonical_key)
        return PIPELINE_OVERRIDES[canonical_key]
    return str(game_profile.get("phase_mode") or "direct")


def _build_phase_order(phase_mode: str, effective_policy: Dict[str, Any]) -> Tuple[List[str], str]:
    phase_order: List[str] = []

    allow_coin_toss = phase_mode in {"veto", "draft"} and bool(effective_policy.get("require_coin_toss"))
    if allow_coin_toss:
        phase_order.append("coin_toss")

    phase1_kind = "none"
    include_phase1 = False

    if phase_mode == "draft":
        include_phase1 = True
        phase1_kind = "draft"
    elif phase_mode == "veto":
        include_phase1 = bool(effective_policy.get("require_map_veto"))
        phase1_kind = "veto" if include_phase1 else "none"
    elif phase_mode == "direct":
        include_phase1 = True
        phase1_kind = "direct"

    if include_phase1:
        phase_order.append("phase1")

    phase_order.extend(["lobby_setup", "live", "results", "completed"])
    normalized = [phase for phase in phase_order if phase in PHASES]
    if not normalized:
        normalized = list(PHASE_FALLBACK_ORDER)

    return normalized, phase1_kind


def _phase_for_match_state(match: Match, phase_order: List[str]) -> str:
    state = str(getattr(match, "state", Match.SCHEDULED))
    if state == Match.LIVE:
        return "live" if "live" in phase_order else phase_order[-1]
    if state == Match.PENDING_RESULT:
        return "results" if "results" in phase_order else phase_order[-1]
    if state in (Match.COMPLETED, Match.FORFEIT, Match.CANCELLED, Match.DISPUTED):
        return "completed" if "completed" in phase_order else phase_order[-1]
    return phase_order[0] if phase_order else "coin_toss"


def _resolve_check_in_window(match: Match, effective_policy: Dict[str, Any]) -> Dict[str, Any]:
    required = bool(effective_policy.get("require_check_in"))
    scheduled_time = getattr(match, "scheduled_time", None)

    opens_at = None
    closes_at = None
    if required:
        closes_at = getattr(match, "check_in_deadline", None)
        if scheduled_time:
            tournament = match.tournament
            open_offset = int(getattr(tournament, "check_in_minutes_before", 0) or 0)
            close_offset = int(getattr(tournament, "check_in_closes_minutes_before", 0) or 0)
            opens_at = scheduled_time - timedelta(minutes=max(0, open_offset))
            if closes_at is None:
                closes_at = scheduled_time - timedelta(minutes=max(0, close_offset))
        if closes_at and opens_at and closes_at < opens_at:
            closes_at = opens_at

    now = timezone.now()
    is_open = bool(required and opens_at and closes_at and opens_at <= now <= closes_at)
    is_pending = bool(required and opens_at and now < opens_at)
    is_closed = bool(required and closes_at and now > closes_at)

    both_checked_in = bool(
        getattr(match, "participant1_checked_in", False)
        and getattr(match, "participant2_checked_in", False)
    )

    return {
        "required": required,
        "opens_at": opens_at.isoformat() if opens_at else None,
        "closes_at": closes_at.isoformat() if closes_at else None,
        "is_open": is_open,
        "is_pending": is_pending,
        "is_closed": is_closed,
        "both_checked_in": both_checked_in,
    }


def _resolve_presence_snapshot(workflow: Dict[str, Any], match: Match) -> Dict[str, Dict[str, Any]]:
    # First check live presence from Redis/memory (authoritative source
    # written by the WebSocket consumer).  Falls back to the workflow blob
    # which may be stale because the consumer never writes there.
    try:
        from apps.match_engine.consumers import get_live_presence_sync
        live = get_live_presence_sync(match.id)
    except Exception:
        live = {}

    presence_blob = _safe_dict(workflow.get("presence"))
    now = timezone.now()

    result: Dict[str, Dict[str, Any]] = {}
    for side in (1, 2):
        side_key = str(side)

        # Prefer live presence from WS consumer store
        live_row = _safe_dict(live.get(side_key))
        if live_row.get("online"):
            checked_in = bool(match.participant1_checked_in if side == 1 else match.participant2_checked_in)
            result[side_key] = {
                "status": str(live_row.get("status") or "online"),
                "online": True,
                "last_seen": None,
                "user_id": live_row.get("user_id"),
                "checked_in": checked_in,
            }
            continue

        # Fallback: read from workflow blob
        row = _safe_dict(presence_blob.get(side_key))
        last_seen_raw = str(row.get("last_seen") or "")
        last_seen_dt = parse_datetime(last_seen_raw) if last_seen_raw else None

        is_online = False
        if last_seen_dt:
            try:
                is_online = (now - last_seen_dt).total_seconds() <= PRESENCE_STALE_SECONDS
            except Exception:
                is_online = False

        raw_status = str(row.get("status") or "").strip().lower()
        if not is_online:
            status = "offline"
        elif raw_status == "away":
            status = "away"
        else:
            status = "online"

        checked_in = bool(match.participant1_checked_in if side == 1 else match.participant2_checked_in)
        result[side_key] = {
            "status": status,
            "online": bool(status != "offline"),
            "last_seen": last_seen_raw or None,
            "user_id": row.get("user_id"),
            "checked_in": checked_in,
        }

    return result


def _build_default_workflow(
    *,
    match: Match,
    phase_mode: str,
    phase_order: List[str],
    phase1_kind: str,
    policy: Dict[str, Any],
    map_pool: List[str],
    best_of: int,
    lobby_info: Dict[str, Any],
) -> Dict[str, Any]:
    credentials = {
        "lobby_code": str(lobby_info.get("lobby_code") or lobby_info.get("room_number") or lobby_info.get("code") or ""),
        "password": str(lobby_info.get("password") or ""),
        "map": str(lobby_info.get("map") or ""),
        "server": str(lobby_info.get("server") or ""),
        "game_mode": str(lobby_info.get("game_mode") or ""),
        "notes": str(lobby_info.get("notes") or ""),
    }

    veto_sequence, veto_time, veto_auto = _resolve_veto_template(match, best_of)
    base = {
        "phase": _phase_for_match_state(match, phase_order),
        "phase_order": list(phase_order),
        "phase1_kind": phase1_kind,
        "mode": phase_mode,
        "policy": policy,
        "coin_toss": {
            "winner_side": None,
            "performed_at": None,
        },
        "veto": {
            "sequence": veto_sequence,
            "step": 0,
            "pool": list(map_pool),
            "bans": [],
            "picks": [],
            "selected_map": credentials["map"],
            "last_action": None,
            # P2.B — server-authoritative timer fields. ``step_expires_at``
            # remains None until the first veto step actually begins (set
            # when phase enters phase1, or by the veto_action handler after
            # each step advance). ``time_per_action_seconds`` /
            # ``auto_random_on_timeout`` mirror the game's
            # ``VetoConfiguration`` so the sweeper task has everything it
            # needs without a second query.
            "time_per_action_seconds": veto_time,
            "auto_random_on_timeout": veto_auto,
            "step_expires_at": None,
        },
        "direct_ready": {"1": False, "2": False},
        "presence": {"1": {}, "2": {}},
        "credentials": credentials,
        "announcements": [],
        "result_submissions": {"1": None, "2": None},
        "result_status": "pending",
        "final_result": None,
    }
    # P2.C — series view. Always present (BO1 is just a trivial series of 1).
    # Derived from match.game_scores so it stays consistent if game results
    # are written via the separate MatchService.submit_game_score path too.
    base["series"] = _compute_series_view(match, base)
    return base


def _ensure_match_workflow(match: Match, persist: bool = False) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], bool]:
    game = getattr(match.tournament, "game", None)
    game_profile = resolve_lobby_game_profile(game)
    game_slug = str(game_profile.get("game_slug") or getattr(game, "slug", "") or "").lower()
    game_key = str(game_profile.get("canonical_game_key") or "")
    phase_mode = _resolve_phase_mode(match, game_profile)

    best_of = int(getattr(match, "best_of", 1) or 1)
    # Single resolution point — tournament override → game default → legacy
    # fallback dict, all inside config_resolver. If everything's empty, fall
    # back to placeholder labels so the UI can still render.
    from apps.games.services.config_resolver import (
        resolve_map_pool,
        resolve_map_pool_by_game_slug,
        resolve_map_pool_meta,
        resolve_game_branding,
        resolve_lobby_options,
    )
    map_pool = resolve_map_pool(match)
    if not map_pool and game_key:
        # Some pipelines normalize the game identifier to a canonical_game_key
        # distinct from game.slug; cover that path too.
        map_pool = resolve_map_pool_by_game_slug(game_key)
    if not map_pool:
        map_pool = ["Map 1", "Map 2", "Map 3", "Map 4", "Map 5"]
    # RP.F — Rich map metadata for premium UX (image URLs + codes). Always a
    # list aligned by name with ``map_pool``; entries may have empty
    # image_url if the game/tournament hasn't seeded images yet.
    map_pool_meta = resolve_map_pool_meta(match)
    # Cover the case where map_pool came from the canonical_game_key fallback
    # (rare) — ensure pool_meta still has entries.
    if not map_pool_meta and map_pool:
        map_pool_meta = [{"name": n, "code": "", "image_url": ""} for n in map_pool]
    game_branding = resolve_game_branding(match)
    lobby_options = resolve_lobby_options(match)

    policy = _resolve_lobby_policy(match)
    effective_policy = _safe_dict(policy.get("effective"))
    phase_order, phase1_kind = _build_phase_order(phase_mode, effective_policy)

    # Override with GameMatchPipeline if one exists for this game
    pipeline_phases = None
    if game:
        try:
            pipeline = game.match_pipeline
            pipeline_phases = pipeline.get_phase_order()
        except Exception:
            pass
    if pipeline_phases:
        # Map pipeline keys to the legacy phase1 system:
        # "direct_ready" and "map_veto" become "phase1" internally
        mapped = []
        for p in pipeline_phases:
            if p == "direct_ready":
                mapped.append("phase1")
                phase1_kind = "direct"
            elif p == "map_veto":
                mapped.append("phase1")
                phase1_kind = "veto"
            elif p in PHASES:
                mapped.append(p)
        if mapped:
            phase_order = mapped

    check_in_window = _resolve_check_in_window(match, effective_policy)
    credential_schema = _credential_schema_for_game(
        game_key=game_key,
        game_slug=game_slug,
        phase_mode=phase_mode,
    )

    lobby_info = _safe_dict(getattr(match, "lobby_info", {}))
    defaults = _build_default_workflow(
        match=match,
        phase_mode=phase_mode,
        phase_order=phase_order,
        phase1_kind=phase1_kind,
        policy=policy,
        map_pool=map_pool,
        best_of=best_of,
        lobby_info=lobby_info,
    )
    # RP.F — Workflow doesn't persist these (they're derived per request),
    # but the room payload builder reads them. Attach to runtime for now;
    # _build_room_payload consumes them.
    runtime_map_pool_meta = map_pool_meta
    runtime_game_branding = game_branding
    runtime_lobby_options = lobby_options

    existing = _safe_dict(lobby_info.get(WORKFLOW_KEY))
    # Migration bridge: absorb old key once, then write under new key.
    if not existing and isinstance(lobby_info.get(LEGACY_WORKFLOW_KEY), dict):
        existing = _safe_dict(lobby_info.get(LEGACY_WORKFLOW_KEY))

    workflow = deepcopy(defaults)
    if existing:
        _deep_merge_dict(workflow, existing)

    workflow["mode"] = phase_mode
    workflow["phase_order"] = list(phase_order)
    workflow["phase1_kind"] = phase1_kind
    workflow["policy"] = policy

    presence = _safe_dict(workflow.get("presence"))
    presence.setdefault("1", {})
    presence.setdefault("2", {})
    workflow["presence"] = presence

    current_phase = str(workflow.get("phase") or "")
    state_phase = _phase_for_match_state(match, phase_order)
    if getattr(match, "state", Match.SCHEDULED) in (
        Match.LIVE,
        Match.PENDING_RESULT,
        Match.COMPLETED,
        Match.FORFEIT,
        Match.CANCELLED,
        Match.DISPUTED,
    ):
        workflow["phase"] = state_phase
    elif current_phase not in phase_order:
        workflow["phase"] = state_phase

    changed = False
    if lobby_info.get(WORKFLOW_KEY) != workflow:
        lobby_info[WORKFLOW_KEY] = workflow
        changed = True

    if LEGACY_WORKFLOW_KEY in lobby_info:
        lobby_info.pop(LEGACY_WORKFLOW_KEY, None)
        changed = True

    credentials = _safe_dict(workflow.get("credentials"))
    credentials.setdefault("lobby_code", str(lobby_info.get("lobby_code") or lobby_info.get("room_number") or lobby_info.get("code") or ""))
    credentials.setdefault("password", str(lobby_info.get("password") or ""))
    workflow["credentials"] = credentials
    top_level_pairs = {
        "lobby_code": credentials.get("lobby_code", ""),
        "room_number": credentials.get("lobby_code", ""),
        "code": credentials.get("lobby_code", ""),
        "password": credentials.get("password", ""),
        "map": credentials.get("map", ""),
        "server": credentials.get("server", ""),
        "game_mode": credentials.get("game_mode", ""),
        "notes": credentials.get("notes", ""),
    }
    for key, value in top_level_pairs.items():
        normalized = str(value or "")
        if str(lobby_info.get(key) or "") != normalized:
            lobby_info[key] = normalized
            changed = True

    if persist and changed and hasattr(match, "save"):
        match.lobby_info = lobby_info
        match.save(update_fields=["lobby_info", "updated_at"])

    presence_snapshot = _resolve_presence_snapshot(workflow, match)
    runtime = {
        "game_name": getattr(game, "display_name", "") or getattr(game, "name", "Game"),
        "game_slug": game_slug,
        "pipeline_game_key": game_key,
        "pipeline_phases": pipeline_phases,
        "phase_mode": phase_mode,
        "credential_schema": credential_schema,
        "best_of": best_of,
        "map_pool": map_pool,
        # RP.F — rich map metadata + game branding from apps/games. FE reads
        # these for image-aware veto cards and per-game theming. Always
        # present; entries may have empty image_url when assets aren't
        # seeded for the game yet.
        "map_pool_meta": runtime_map_pool_meta,
        "game_branding": runtime_game_branding,
        "lobby_options": runtime_lobby_options,
        "phase_order": phase_order,
        "phase1_kind": phase1_kind,
        "policy": policy,
        "check_in_window": check_in_window,
        "presence": presence_snapshot,
    }

    return lobby_info, workflow, runtime, changed


def _resolve_match_room_access(
    user,
    match: Match,
    *,
    admin_mode_requested: bool = False,
) -> Dict[str, Any]:
    if not user or not getattr(user, "is_authenticated", False):
        return {
            "allowed": False,
            "is_staff": False,
            "admin_mode": False,
            "user_side": None,
            "user_id": None,
            "denied_reason": "not_authenticated",
            "lobby_opens_at": None,
        }

    is_official_staff = bool(getattr(user, "is_staff", False) or match.tournament.organizer_id == user.id)
    user_side = None

    if match.participant1_id == user.id:
        user_side = 1
    elif match.participant2_id == user.id:
        user_side = 2

    # Fallback: participant IDs may store Registration.id instead of User.id
    if user_side is None:
        try:
            from apps.tournaments.models.registration import Registration

            user_reg_ids = set(
                Registration.objects.filter(
                    user=user,
                    tournament_id=match.tournament_id,
                    is_deleted=False,
                ).values_list("id", flat=True)
            )
            if match.participant1_id in user_reg_ids:
                user_side = 1
            elif match.participant2_id in user_reg_ids:
                user_side = 2
        except Exception:
            pass

    # Fallback: team-based tournaments — check TeamMembership
    if user_side is None:
        try:
            from apps.organizations.models import TeamMembership

            user_team_ids = set(
                TeamMembership.objects.filter(
                    user=user,
                    status=TeamMembership.Status.ACTIVE,
                ).values_list("team_id", flat=True)
            )
            if match.participant1_id in user_team_ids:
                user_side = 1
            elif match.participant2_id in user_team_ids:
                user_side = 2
        except Exception:
            user_side = None

    # Event staff who run matches get in too. Only checked for people who are not playing this match.
    if user_side is None and not is_official_staff:
        from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker

        is_official_staff = StaffPermissionChecker(match.tournament, user).has_any(("manage_brackets", "can_referee_matches"))

    denied_reason = None
    lobby_opens_at = None
    lobby_closes_at = None
    is_participant = user_side in (1, 2)
    is_staff_mode = bool(is_official_staff and (admin_mode_requested or not is_participant))

    if is_participant and not is_staff_mode:
        lobby_access = resolve_participant_lobby_access(match)
        denied_reason = lobby_access.get("denied_reason")
        lobby_opens_at = lobby_access.get("lobby_opens_at")
        lobby_closes_at = lobby_access.get("lobby_closes_at")
    elif not is_staff_mode and not is_participant:
        denied_reason = "forbidden"

    return {
        "allowed": bool(is_staff_mode or (is_participant and denied_reason is None)),
        "is_staff": is_staff_mode,
        "is_official_staff": is_official_staff,
        "admin_mode": is_staff_mode,
        "user_side": None if is_staff_mode else user_side,
        "user_id": user.id,
        "denied_reason": denied_reason,
        "lobby_opens_at": lobby_opens_at,
        "lobby_closes_at": lobby_closes_at,
    }


def _fallback_avatar_url(seed: str) -> str:
    token = str(seed or "?").strip()[:2] or "??"
    return f"https://ui-avatars.com/api/?name={token}&background=0A0A0E&color=fff&size=64"


def _normalize_media_url(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    # Absolute URL (e.g. Cloudinary CDN) — pass through.
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw
    # Already has leading slash — use as-is (e.g. /media/media/…).
    if raw.startswith("/"):
        return raw
    # Bare relative DB path — prepend MEDIA_URL.
    return "/media/" + raw


def _participant_media_map(match: Match) -> Dict[int, str]:
    participant_ids = {int(pid) for pid in (match.participant1_id, match.participant2_id) if pid}
    if not participant_ids:
        return {}

    media_map: Dict[int, str] = {}
    tournament = match.tournament

    if getattr(tournament, "participation_type", "") == "team":
        from apps.organizations.models import Team

        for team in Team.objects.filter(id__in=participant_ids).only("id", "logo"):
            logo_url = ""
            try:
                if team.logo:
                    logo_url = _normalize_media_url(str(team.logo.url or ""))
            except Exception:
                logo_url = ""
            media_map[team.id] = logo_url

        # Fallback: for teams without logos, use registrant avatar
        empty_team_ids = {tid for tid, url in media_map.items() if not url}
        if empty_team_ids:
            from apps.tournaments.models.registration import Registration
            for reg in Registration.objects.filter(
                tournament=tournament,
                team_id__in=empty_team_ids,
            ).select_related("user", "user__profile")[:len(empty_team_ids)]:
                if reg.team_id and not media_map.get(reg.team_id):
                    avatar_url = ""
                    try:
                        profile = getattr(reg.user, "profile", None)
                        if profile:
                            avatar_url = _normalize_media_url(profile.get_avatar_url() or "")
                    except Exception:
                        pass
                    media_map[reg.team_id] = avatar_url or _fallback_avatar_url(getattr(reg.user, "username", ""))
        return media_map

    from django.contrib.auth import get_user_model

    User = get_user_model()
    users = User.objects.filter(id__in=participant_ids).select_related("profile")
    for user in users:
        avatar_url = ""
        try:
            profile = getattr(user, "profile", None)
            if profile:
                avatar_url = _normalize_media_url(profile.get_avatar_url() or "")
        except Exception:
            avatar_url = ""
        media_map[user.id] = avatar_url or _fallback_avatar_url(getattr(user, "username", ""))

    return media_map


def _serialize_match_snapshot(match: Match) -> Dict[str, Any]:
    return {
        "id": match.id,
        "state": match.state,
        "state_display": match.get_state_display(),
        "participant1_score": match.participant1_score,
        "participant2_score": match.participant2_score,
        "winner_id": match.winner_id,
        "loser_id": match.loser_id,
        "participant1_checked_in": bool(match.participant1_checked_in),
        "participant2_checked_in": bool(match.participant2_checked_in),
        "scheduled_time": match.scheduled_time.isoformat() if match.scheduled_time else None,
    }


def _submission_team_id_for_side(match: Match, side: int) -> Optional[int]:
    if side == 1:
        return match.participant1_id
    if side == 2:
        return match.participant2_id
    return None


def _safe_submission_proof_url(submission: MatchResultSubmission) -> str:
    proof = getattr(submission, "proof_screenshot", None)
    if proof:
        try:
            return reverse("dashboard:competitive_match_proof_file", args=[submission.pk])
        except Exception:
            pass
    return _normalize_media_url(str(submission.proof_screenshot_url or ""))


def _serialize_side_submission(submission: MatchResultSubmission, side: int) -> Dict[str, Any]:
    payload = _safe_dict(submission.raw_result_payload)
    score_p1 = payload.get("score_p1")
    score_p2 = payload.get("score_p2")

    if score_p1 is None or score_p2 is None:
        score_for = payload.get("score_for")
        score_against = payload.get("score_against")
        if side == 1:
            score_p1 = score_for
            score_p2 = score_against
        else:
            score_p1 = score_against
            score_p2 = score_for

    if side == 1:
        score_for = score_p1
        score_against = score_p2
    else:
        score_for = score_p2
        score_against = score_p1

    return {
        "submission_id": submission.id,
        "status": submission.status,
        "score_for": score_for,
        "score_against": score_against,
        "score_p1": score_p1,
        "score_p2": score_p2,
        "note": str(submission.submitter_notes or ""),
        "proof_screenshot_url": _safe_submission_proof_url(submission),
        "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
    }


def _side_submission_map(match: Match) -> Dict[int, MatchResultSubmission]:
    teams = {1: match.participant1_id, 2: match.participant2_id}
    team_ids = [tid for tid in teams.values() if tid]
    if not team_ids:
        return {}

    rows = MatchResultSubmission.objects.filter(match=match, submitted_by_team_id__in=team_ids).order_by("-submitted_at")
    resolved: Dict[int, MatchResultSubmission] = {}

    for row in rows:
        for side, team_id in teams.items():
            if team_id and row.submitted_by_team_id == team_id and side not in resolved:
                resolved[side] = row
                break
        if len(resolved) == 2:
            break

    return resolved


def _build_room_payload(
    match: Match,
    access: Dict[str, Any],
    lobby_info: Dict[str, Any],
    workflow: Dict[str, Any],
    runtime: Dict[str, Any],
) -> Dict[str, Any]:
    user_side = access.get("user_side")
    is_host = user_side == 1
    workflow_payload = _safe_dict(workflow)
    # The platform's auto-generated match code is not a room number: show one only once the host has entered it.
    shown_info = public_lobby_info(lobby_info)
    if str(_safe_dict(lobby_info).get("lobby_code") or "").strip() and not shown_info.get("lobby_code"):
        creds = dict(_safe_dict(workflow_payload.get("credentials")))
        creds["lobby_code"] = ""
        workflow_payload["credentials"] = creds
        lobby_info = shown_info
    workflow_payload["phase_order"] = _safe_list(runtime.get("phase_order"))
    _resolved_phase1_kind = str(runtime.get("phase1_kind") or workflow_payload.get("phase1_kind") or "none")
    workflow_payload["phase1_kind"] = _resolved_phase1_kind
    # P2.D — additive canonical alias. ``phase1_kind`` is preserved for the
    # existing FE dispatcher; ``phase_kind`` is the same value under the
    # name future FE code should switch to (P2.E migrates the FE; back-end
    # broadcasts both forever for safety).
    workflow_payload["phase_kind"] = _resolved_phase1_kind
    workflow_payload["policy"] = _safe_dict(runtime.get("policy"))
    check_in_payload = _safe_dict(runtime.get("check_in_window"))
    if workflow_payload["phase1_kind"] == "direct":
        # Direct-ready is the authoritative readiness gate; expose check-in as passive status only.
        check_in_payload["required"] = False
        check_in_payload["passive"] = True
        check_in_payload["passive_reason"] = "direct_ready_authoritative"
    workflow_payload["check_in_window"] = check_in_payload
    workflow_payload["presence"] = _safe_dict(runtime.get("presence"))

    merged_submissions = _safe_dict(workflow_payload.get("result_submissions"))
    for side, submission in _side_submission_map(match).items():
        merged_submissions[str(side)] = _serialize_side_submission(submission, side)
    viewer_submission = merged_submissions.get(str(user_side)) if user_side in (1, 2) else None
    can_submit_result = bool(user_side in (1, 2) and not isinstance(viewer_submission, dict))

    masked_submissions, result_visibility = _mask_result_submissions_for_view(
        submissions=merged_submissions,
        access=access,
    )

    workflow_payload["result_submissions"] = masked_submissions
    workflow_payload["result_visibility"] = result_visibility
    # P2.C — always recompute series view from canonical match.game_scores so
    # game results recorded via either path (workflow submit_result or
    # MatchService.submit_game_score) project consistently to clients.
    workflow_payload["series"] = _compute_series_view(match, workflow_payload)
    # RP.F — Premium UX surfaces. ``map_pool_meta`` carries name+image+code
    # objects from apps/games (single source of truth). ``game_branding``
    # carries per-game colors + logo URL for consistent theming. Both are
    # additive — older FE code that only reads ``workflow.veto.pool`` (names)
    # keeps working.
    workflow_payload["map_pool_meta"] = _safe_list(runtime.get("map_pool_meta"))
    workflow_payload["game_branding"] = _safe_dict(runtime.get("game_branding"))
    workflow_payload["lobby_options"] = _safe_dict(runtime.get("lobby_options"))

    participant_media = _participant_media_map(match)
    match_rules = _build_match_rules(match, runtime)
    admin_query: Dict[str, str] = {}
    if access.get("admin_mode"):
        admin_query["admin"] = "1"

    admin_suffix = f"?{urlencode(admin_query)}" if admin_query else ""
    websocket_path = f"/ws/match/{match.id}/"
    if admin_query:
        websocket_path = f"{websocket_path}?{urlencode(admin_query)}"

    # Canonical participant resolution — bracket node wins over TBA Match row.
    try:
        from apps.tournaments.services.match_read_model import MatchReadModel
        _room_read_model = MatchReadModel.for_tournament(match.tournament)
        _room_view = _room_read_model.by_id(match.id) or {}
    except Exception:
        _room_view = {}

    _c_p1_id = _room_view.get('participant1_id') if _room_view else None
    _c_p2_id = _room_view.get('participant2_id') if _room_view else None
    _c_p1_name = _room_view.get('participant1_name') if _room_view else ''
    _c_p2_name = _room_view.get('participant2_name') if _room_view else ''
    canon_p1_id = _c_p1_id or match.participant1_id
    canon_p2_id = _c_p2_id or match.participant2_id
    canon_p1_name = (_c_p1_name or match.participant1_name or 'TBD')
    canon_p2_name = (_c_p2_name or match.participant2_name or 'TBD')
    canon_round_number = (
        _room_view.get('round_number') if _room_view else None
    ) or match.round_number
    canon_winner_id = (
        _room_view.get('winner_id') if _room_view else None
    ) or match.winner_id

    return {
        "match": {
            "id": match.id,
            "state": match.state,
            "state_display": match.get_state_display(),
            "round_number": canon_round_number,
            "round_label": _room_view.get("round_label", ""),
            "stage": _room_view.get("stage", ""),
            "match_number": match.match_number,
            "participant1": {
                "id": canon_p1_id,
                "name": canon_p1_name,
                "score": match.participant1_score,
                "checked_in": bool(match.participant1_checked_in),
                "logo_url": participant_media.get(canon_p1_id, ""),
            },
            "participant2": {
                "id": canon_p2_id,
                "name": canon_p2_name,
                "score": match.participant2_score,
                "checked_in": bool(match.participant2_checked_in),
                "logo_url": participant_media.get(canon_p2_id, ""),
            },
            "winner_id": canon_winner_id,
            "best_of": runtime["best_of"],
            "scheduled_time": match.scheduled_time.isoformat() if match.scheduled_time else None,
            "started_at": match.started_at.isoformat() if match.started_at else None,
            "completed_at": match.completed_at.isoformat() if match.completed_at else None,
            "lobby_closes_at": access.get("lobby_closes_at").isoformat() if access.get("lobby_closes_at") else None,
        },
        "tournament": {
            "id": match.tournament_id,
            "slug": match.tournament.slug,
            "name": match.tournament.name,
        },
        "game": {
            "name": runtime["game_name"],
            "slug": runtime["game_slug"],
            "pipeline_game_key": runtime.get("pipeline_game_key", ""),
            "pipeline_phases": runtime.get("pipeline_phases") or [],
            "phase_mode": runtime["phase_mode"],
            "map_pool": runtime["map_pool"],
            "credentials_schema": _safe_list(runtime.get("credential_schema")),
            "match_rules": match_rules,
        },
        "lobby": {
            "lobby_code": str(lobby_info.get("lobby_code") or ""),
            "room_number": str(lobby_info.get("lobby_code") or lobby_info.get("room_number") or ""),
            "password": str(lobby_info.get("password") or ""),
            "map": str(lobby_info.get("map") or ""),
            "server": str(lobby_info.get("server") or ""),
            "game_mode": str(lobby_info.get("game_mode") or ""),
            "notes": str(lobby_info.get("notes") or ""),
        },
        "pipeline": {
            "phase_order": workflow_payload.get("phase_order"),
            "phase1_kind": workflow_payload.get("phase1_kind"),
            "policy": workflow_payload.get("policy"),
        },
        "check_in": check_in_payload,
        "presence": workflow_payload.get("presence"),
        "workflow": workflow_payload,
        "me": {
            "user_id": access.get("user_id"),
            "side": user_side,
            "is_host": bool(is_host),
            "is_staff": bool(access.get("is_staff")),
            "admin_mode": bool(access.get("admin_mode")),
            "can_edit_credentials": bool(access.get("is_staff") or is_host),
            "can_submit_result": can_submit_result,
            "can_force_phase": bool(access.get("admin_mode")),
            "can_override_result": bool(access.get("admin_mode")),
            "can_broadcast_system": bool(access.get("admin_mode")),
        },
        "urls": {
            "workflow": reverse("tournaments:match_room_workflow", kwargs={"slug": match.tournament.slug, "match_id": match.id}) + admin_suffix,
            "check_in": reverse("tournaments:match_room_checkin", kwargs={"slug": match.tournament.slug, "match_id": match.id}) + admin_suffix,
            "submit_result": reverse("tournaments:submit_result", kwargs={"slug": match.tournament.slug, "match_id": match.id}),
            "report_dispute": reverse("tournaments:report_dispute", kwargs={"slug": match.tournament.slug, "match_id": match.id}),
            "match_detail": reverse("tournaments:match_detail", kwargs={"slug": match.tournament.slug, "match_id": match.id}),
            "hub": reverse("tournaments:tournament_hub", kwargs={"slug": match.tournament.slug}),
            "match_manager": reverse("toc:hub", kwargs={"slug": match.tournament.slug}) + "#matches" if access.get("admin_mode") else "",
            "bracket": reverse("tournaments:bracket", kwargs={"slug": match.tournament.slug}),
            "support": reverse("tournaments:hub_support_api", kwargs={"slug": match.tournament.slug}),
        },
        "websocket": {
            "path": websocket_path,
        },
        "clips": _build_room_clips_payload(match),
    }


def _build_room_clips_payload(match: Match) -> Dict[str, Any]:
    try:
        from apps.tournaments.models.clip import ClipSubmission
        from apps.tournaments.services import clip_submission_service as clip_svc
        from apps.tournaments.views.clips import build_clips_client_config

        clip_settings = clip_svc.get_or_create_clip_settings(match.tournament)
        drive_ready = clip_svc.drive_ready(clip_settings, match.tournament)
        cfg = build_clips_client_config(
            tournament=match.tournament,
            clip_settings=clip_settings,
            source=ClipSubmission.SOURCE_MATCH_ROOM,
            match_id=match.id,
        )
        cfg["enabled"] = bool(clip_settings.enabled and drive_ready)
        return cfg
    except Exception:
        return {"enabled": False}


def _broadcast_match_room_event(match: Match, event_name: str, *, message: str = "") -> None:
    channel_layer = get_channel_layer()
    if not channel_layer:
        return

    event = {
        "event": event_name,
        "payload": {"message": message} if message else {},
        "match_id": match.id,
        "timestamp": timezone.now().isoformat(),
    }

    try:
        async_to_sync(channel_layer.group_send)(
            f"match_{match.id}",
            {
                "type": "match_room_event",
                "data": event,
            },
        )
    except Exception:
        logger.exception("Failed broadcasting match room event", extra={"match_id": match.id, "event": event_name})



def _evidence_missing(required: bool, *submissions) -> bool:
    return bool(required) and any(
        not (sub and (sub.proof_screenshot or sub.proof_screenshot_url)) for sub in submissions
    )


def _save_tolerating_storage_outage(submission) -> bool:
    """Save a result submission; if the evidence image cannot be stored (provider outage) save the score without it.

    The score and confirmation flow must never depend on object storage. Returns True when the image was dropped.
    """
    proof = submission.proof_screenshot
    pending = bool(proof) and not getattr(proof, "_committed", True)
    if not (pending and origin.is_open()):
        try:
            submission.save()
            return False
        except Exception as exc:
            if not pending or not origin.is_provider_error(exc):
                raise
            origin.trip()
    submission.proof_screenshot = None
    submission.save()
    return True


class MatchRoomView(LoginRequiredMixin, DetailView):
    """Participant/staff match room."""

    model = Match
    template_name = "tournaments/match_room/room.html"
    context_object_name = "match"
    pk_url_kwarg = "match_id"

    def get_queryset(self):
        tournament_slug = self.kwargs.get("slug")
        return Match.objects.filter(
            tournament__slug=tournament_slug,
            is_deleted=False,
        ).select_related(
            "tournament",
            "tournament__game",
            "tournament__organizer",
        )

    def get_object(self, queryset=None):
        if queryset is None:
            queryset = self.get_queryset()
        match_id = self.kwargs.get(self.pk_url_kwarg)
        try:
            return queryset.get(pk=match_id)
        except Match.DoesNotExist as exc:
            raise Http404("Match not found.") from exc

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        if "admin_token" in request.GET:
            query = request.GET.copy()
            del query["admin_token"]
            suffix = f"?{query.urlencode()}" if query else ""
            response = redirect(f"{request.path}{suffix}")
            response["Referrer-Policy"] = "no-referrer"
            return response

        self.access = _resolve_match_room_access(
            request.user,
            self.object,
            admin_mode_requested=_is_truthy(request.GET.get("admin")),
        )

        if (
            self.access.get("user_side") in (1, 2)
            and self.object.state in {Match.COMPLETED, Match.FORFEIT, Match.DISPUTED}
        ):
            # Read-only access to the result for an assigned participant.
            self.access = {**self.access, "allowed": True}

        if not self.access["allowed"]:
            denied = self.access.get("denied_reason")
            # Participants of an in-progress match can still load the room after the
            # lobby's time window technically closes — they may need to finalize
            # credentials / submit results. Only block on terminal match states.
            terminal_match_states = {Match.COMPLETED, Match.FORFEIT, Match.CANCELLED, Match.DISPUTED}
            if (
                denied == "lobby_closed"
                and self.access.get("user_side") in (1, 2)
                and self.object.state not in terminal_match_states
            ):
                self.access = dict(self.access)
                self.access["allowed"] = True
            else:
                if denied == "lobby_not_open":
                    opens_at = self.access.get("lobby_opens_at")
                    if opens_at:
                        try:
                            opens_at_label = timezone.localtime(opens_at).strftime("%b %d, %I:%M %p")
                        except Exception:
                            opens_at_label = str(opens_at)
                        messages.info(
                            request,
                            f"Match lobby opens at {opens_at_label} ({LOBBY_OPENS_BEFORE_MINUTES} minutes before kickoff).",
                        )
                    else:
                        messages.info(request, f"Match lobby opens {LOBBY_OPENS_BEFORE_MINUTES} minutes before kickoff.")
                elif denied == "lobby_closed":
                    messages.warning(
                        request,
                        "Match lobby has closed. Contact an admin if you need to reschedule.",
                    )
                else:
                    messages.warning(request, "Only match participants and TOC-authorized admins can access the match lobby.")
                return redirect(
                    "tournaments:match_detail",
                    slug=self.object.tournament.slug,
                    match_id=self.object.id,
                )

        self.user_side = self.access.get("user_side")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        context = self.get_context_data(object=self.object)
        return self.render_to_response(context)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        match = self.object

        lobby_info, workflow, runtime, _changed = _ensure_match_workflow(match, persist=True)
        room_payload = _build_room_payload(match, self.access, lobby_info, workflow, runtime)

        context["tournament"] = match.tournament
        context["user_side"] = self.user_side
        context["is_staff_view"] = bool(self.access.get("is_staff"))
        context["room_payload"] = room_payload

        return context


class MatchCheckInView(LoginRequiredMixin, View):
    """POST endpoint for match check-in."""

    def post(self, request, slug, match_id):
        match = get_object_or_404(
            Match,
            id=match_id,
            tournament__slug=slug,
            is_deleted=False,
        )

        if match.state not in (Match.CHECK_IN, Match.SCHEDULED):
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"success": False, "error": "check_in_unavailable"}, status=400)
            messages.error(request, "Check-in is not available for this match.")
            return redirect("tournaments:match_room", slug=slug, match_id=match_id)

        access = _resolve_match_room_access(request.user, match)
        if not access["allowed"]:
            denied = access.get("denied_reason")
            if denied == "lobby_not_open":
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({"success": False, "error": "lobby_not_open"}, status=403)
                opens_at = access.get("lobby_opens_at")
                if opens_at:
                    try:
                        opens_at_label = timezone.localtime(opens_at).strftime("%b %d, %I:%M %p")
                    except Exception:
                        opens_at_label = str(opens_at)
                    messages.error(request, f"Match lobby opens at {opens_at_label}.")
                else:
                    messages.error(request, f"Match lobby opens {LOBBY_OPENS_BEFORE_MINUTES} minutes before kickoff.")
                return redirect("tournaments:match_detail", slug=slug, match_id=match_id)
            if denied == "lobby_closed":
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({"success": False, "error": "lobby_closed"}, status=403)
                messages.error(request, "Match lobby has closed. Contact an admin to reschedule.")
                return redirect("tournaments:match_detail", slug=slug, match_id=match_id)
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"success": False, "error": "forbidden"}, status=403)
            messages.error(request, "Only participants can check in for this match.")
            return redirect("tournaments:match_detail", slug=slug, match_id=match_id)

        _lobby_info, _workflow, runtime, _changed = _ensure_match_workflow(match, persist=True)
        check_in_window = _safe_dict(runtime.get("check_in_window"))
        if check_in_window.get("required"):
            if check_in_window.get("is_pending"):
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({"success": False, "error": "check_in_not_open"}, status=400)
                messages.error(request, "Check-in window is not open yet.")
                return redirect("tournaments:match_room", slug=slug, match_id=match_id)

            if check_in_window.get("is_closed"):
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({"success": False, "error": "check_in_closed"}, status=400)
                messages.error(request, "Check-in window is closed for this match.")
                return redirect("tournaments:match_room", slug=slug, match_id=match_id)

        updated = False
        if access["user_side"] == 1 and not match.participant1_checked_in:
            match.participant1_checked_in = True
            updated = True
        elif access["user_side"] == 2 and not match.participant2_checked_in:
            match.participant2_checked_in = True
            updated = True

        if updated:
            if match.participant1_checked_in and match.participant2_checked_in and match.state in (Match.SCHEDULED, Match.CHECK_IN):
                match.state = Match.READY

            match.save(
                update_fields=[
                    "participant1_checked_in",
                    "participant2_checked_in",
                    "state",
                    "updated_at",
                ]
            )

            lobby_info, workflow, runtime, _ = _ensure_match_workflow(match, persist=True)
            payload = _build_room_payload(match, access, lobby_info, workflow, runtime)
            _broadcast_match_room_event(match, "checkin_updated")

            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse(
                    {
                        "success": True,
                        "checked_in": True,
                        "both_ready": bool(match.participant1_checked_in and match.participant2_checked_in),
                        "match_state": match.state,
                        "room": payload,
                    }
                )

            messages.success(request, "Check-in successful!")
        else:
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"success": True, "checked_in": False, "already_checked_in": True})
            messages.info(request, "Already checked in.")

        return redirect("tournaments:match_room", slug=slug, match_id=match_id)


@method_decorator(csrf_protect, name='dispatch')
class MatchRoomWorkflowView(LoginRequiredMixin, View):
    """JSON API for match lobby workflow actions."""

    def _load_match(self, slug: str, match_id: int) -> Match:
        return get_object_or_404(
            Match.objects.select_related("tournament", "tournament__game", "tournament__organizer"),
            id=match_id,
            tournament__slug=slug,
            is_deleted=False,
        )

    @staticmethod
    def _parse_side(value: Any) -> Optional[int]:
        try:
            side = int(value)
        except (TypeError, ValueError):
            return None
        return side if side in (1, 2) else None

    def _resolve_actor_side(self, access: Dict[str, Any], payload: Dict[str, Any]) -> Optional[int]:
        if access.get("is_staff"):
            explicit_side = self._parse_side(payload.get("acting_side") or payload.get("side"))
            if explicit_side in (1, 2):
                return explicit_side
        return self._parse_side(access.get("user_side"))

    @staticmethod
    def _parse_int(raw_value: Any, field_name: str) -> int:
        try:
            value = int(raw_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field_name} must be a number") from exc
        if value < 0:
            raise ValueError(f"{field_name} must be >= 0")
        return value

    def get(self, request, slug, match_id):
        match = self._load_match(slug, match_id)
        access = _resolve_match_room_access(
            request.user,
            match,
            admin_mode_requested=_is_truthy(request.GET.get("admin")),
        )
        can_view_result = (
            access.get("user_side") in (1, 2)
            and match.state in {Match.COMPLETED, Match.FORFEIT, Match.DISPUTED}
        )
        if not access["allowed"] and not can_view_result:
            denied_reason = access.get("denied_reason")
            # Participants whose lobby technically closed by time may still load the room
            # to read state (e.g., submit results, view final outcome) so long as the
            # match itself hasn't reached a terminal state.
            terminal_match_states = {Match.COMPLETED, Match.FORFEIT, Match.CANCELLED, Match.DISPUTED}
            if (
                denied_reason == "lobby_closed"
                and access.get("user_side") in (1, 2)
                and match.state not in terminal_match_states
            ):
                access = dict(access)
                access["allowed"] = True
            else:
                if denied_reason == "lobby_not_open":
                    return JsonResponse({"success": False, "error": "lobby_not_open"}, status=403)
                return JsonResponse({"success": False, "error": "forbidden"}, status=403)

        lobby_info, workflow, runtime, _ = _ensure_match_workflow(match, persist=True)
        payload = _build_room_payload(match, access, lobby_info, workflow, runtime)
        response = JsonResponse({"success": True, "room": payload})
        response["Cache-Control"] = "private, no-store"
        return response

    def post(self, request, slug, match_id):
        body: Dict[str, Any] = {}
        files = request.FILES

        content_type = str(request.content_type or "").lower()
        if "application/json" in content_type:
            try:
                parsed = json.loads(request.body or "{}")
                if isinstance(parsed, dict):
                    body = parsed
            except json.JSONDecodeError:
                return JsonResponse({"success": False, "error": "invalid_json"}, status=400)
        else:
            body = dict(request.POST.items())

        action = str(body.get("action") or "").strip().lower()
        if not action:
            return JsonResponse({"success": False, "error": "action_required"}, status=400)

        event_message = "Workflow updated."

        with transaction.atomic():
            match = self._load_match(slug, match_id)
            match = Match.objects.select_for_update().get(pk=match.pk)
            previous_state = match.state
            previous_winner_id = match.winner_id

            access = _resolve_match_room_access(
                request.user,
                match,
                admin_mode_requested=_is_truthy(request.GET.get("admin")),
            )
            if not access["allowed"]:
                denied_reason = access.get("denied_reason")
                # Participants whose lobby has technically closed (by time) may still
                # finalize an in-flight match — submitting results, sharing credentials,
                # confirming readiness — provided the match is not in a terminal state.
                bypass_actions = {"submit_result", "save_credentials", "start_live", "start_results", "direct_ready", "presence_ping", "sync_presence"}
                terminal_match_states = {Match.COMPLETED, Match.FORFEIT, Match.CANCELLED, Match.DISPUTED}
                if (
                    action in bypass_actions
                    and denied_reason == "lobby_closed"
                    and access.get("user_side") in (1, 2)
                    and match.state not in terminal_match_states
                ):
                    access = dict(access)
                    access["allowed"] = True
                else:
                    if denied_reason == "lobby_not_open":
                        return JsonResponse({"success": False, "error": "lobby_not_open"}, status=403)
                    return JsonResponse({"success": False, "error": "forbidden"}, status=403)

            lobby_info, workflow, runtime, _ = _ensure_match_workflow(match, persist=False)

            try:
                changed, event_message = self._apply_action(
                    match=match,
                    access=access,
                    lobby_info=lobby_info,
                    workflow=workflow,
                    runtime=runtime,
                    action=action,
                    payload=body,
                    files=files,
                )
            except ValueError as exc:
                return JsonResponse({"success": False, "error": str(exc)}, status=400)

            if changed:
                match.lobby_info = lobby_info
                match.save(
                    update_fields=[
                        "lobby_info",
                        "participant1_checked_in",
                        "participant2_checked_in",
                        "state",
                        "started_at",
                        "completed_at",
                        "participant1_score",
                        "participant2_score",
                        "winner_id",
                        "loser_id",
                        # P2.C — persists per-game series records appended by
                        # the BO3+ branch of submit_result / admin_override.
                        "game_scores",
                        "updated_at",
                    ]
                )

                should_advance_bracket = bool(
                    match.state in (Match.COMPLETED, Match.FORFEIT)
                    and match.winner_id
                    and (
                        previous_state not in (Match.COMPLETED, Match.FORFEIT)
                        or previous_winner_id != match.winner_id
                    )
                )
                if should_advance_bracket:
                    try:
                        from apps.tournaments.services.bracket_service import BracketService

                        BracketService.update_bracket_after_match(match)
                    except Exception as exc:
                        logger.warning(
                            "Match room workflow failed to advance bracket for match %s: %s",
                            match.id,
                            exc,
                        )

        match = self._load_match(slug, match_id)
        access = _resolve_match_room_access(
            request.user,
            match,
            admin_mode_requested=_is_truthy(request.GET.get("admin")),
        )
        lobby_info, workflow, runtime, _ = _ensure_match_workflow(match, persist=False)
        room_payload = _build_room_payload(match, access, lobby_info, workflow, runtime)

        if changed:
            _broadcast_match_room_event(
                match,
                "workflow_updated",
                message=event_message if action == "system_announcement" else "",
            )

        return JsonResponse(
            {
                "success": True,
                "updated": bool(changed),
                "message": event_message,
                "room": room_payload,
            }
        )

    def _apply_action(
        self,
        *,
        match: Match,
        access: Dict[str, Any],
        lobby_info: Dict[str, Any],
        workflow: Dict[str, Any],
        runtime: Dict[str, Any],
        action: str,
        payload: Dict[str, Any],
        files,
    ) -> Tuple[bool, str]:
        phase = str(workflow.get("phase") or "coin_toss")
        mode = str(workflow.get("mode") or runtime["phase_mode"])
        phase_order = workflow.get("phase_order") if isinstance(workflow.get("phase_order"), list) else runtime.get("phase_order")
        if not isinstance(phase_order, list) or not phase_order:
            phase_order = list(PHASE_FALLBACK_ORDER)

        if phase not in phase_order:
            phase = phase_order[0]
            workflow["phase"] = phase

        policy_effective = _safe_dict(_safe_dict(runtime.get("policy")).get("effective"))
        check_in_window = _safe_dict(runtime.get("check_in_window"))
        actor_side = self._resolve_actor_side(access, payload)
        is_staff = bool(access.get("is_staff"))
        is_admin_mode = bool(access.get("admin_mode"))

        def _next_phase(current_phase: str, fallback: str = "lobby_setup") -> str:
            if current_phase in phase_order:
                idx = phase_order.index(current_phase)
                if idx + 1 < len(phase_order):
                    return str(phase_order[idx + 1])
            if fallback in phase_order:
                return fallback
            return str(phase_order[-1])

        def _assert_checkin_gate(*, allow_direct_ready_action: bool = False, setup_phase: bool = False) -> None:
            if not bool(policy_effective.get("require_check_in")):
                return
            if is_staff and is_admin_mode:
                return

            current_phase = str(workflow.get("phase") or phase or "").strip().lower()

            if mode == "direct":
                progressed_direct_phases = {"lobby_setup", "live", "results", "completed"}
                progressed_direct_states = {
                    Match.READY,
                    Match.LIVE,
                    Match.PENDING_RESULT,
                    Match.COMPLETED,
                    Match.FORFEIT,
                    Match.CANCELLED,
                    Match.DISPUTED,
                }

                # Once direct-ready has advanced the room, legacy ready-confirmation
                # blockers must never re-appear.
                if current_phase in progressed_direct_phases or match.state in progressed_direct_states:
                    return

                if allow_direct_ready_action:
                    return
                if match.participant1_checked_in and match.participant2_checked_in:
                    return
                missing = []
                if not match.participant1_checked_in:
                    missing.append(match.participant1_name or "Side 1")
                if not match.participant2_checked_in:
                    missing.append(match.participant2_name or "Side 2")
                raise ValueError("Waiting for ready confirmation: " + ", ".join(missing) + ".")

            if match.participant1_checked_in and match.participant2_checked_in:
                return
            # For pre-match setup actions (coin toss, map veto, credentials),
            # don't block on check-in window timing. The lobby-open access check
            # upstream already ensures the room is reachable; per-action presence
            # checks (JS waitingLocked + actor_side validation) provide the rest.
            if setup_phase:
                return
            if check_in_window.get("is_pending"):
                raise ValueError("Check-in window has not opened yet.")
            if check_in_window.get("is_closed"):
                raise ValueError("Check-in window is closed and both teams are not checked in.")
            missing = []
            if not match.participant1_checked_in:
                missing.append(match.participant1_name or "Side 1")
            if not match.participant2_checked_in:
                missing.append(match.participant2_name or "Side 2")
            raise ValueError("Waiting for check-in: " + ", ".join(missing) + ".")

        def _latest_submission_for_side(side: int) -> Optional[MatchResultSubmission]:
            team_id = _submission_team_id_for_side(match, side)
            if not team_id:
                return None
            # Exclude archived submissions (from prior match resets) — only
            # the ACTIVE submission for this side is relevant for result processing.
            return (
                MatchResultSubmission.objects.filter(
                    match=match, submitted_by_team_id=team_id, is_archived=False,
                )
                .order_by("-submitted_at")
                .first()
            )

        def _persist_side_submission(
            *,
            side: int,
            score_for: int,
            score_against: int,
            note: str,
            proof_file,
            proof_url: str,
        ) -> MatchResultSubmission:
            team_id = _submission_team_id_for_side(match, side)
            if not team_id:
                raise ValueError("Unable to resolve participant team for submission.")

            score_p1 = score_for if side == 1 else score_against
            score_p2 = score_against if side == 1 else score_for

            submission_payload = {
                "side": side,
                "score_for": score_for,
                "score_against": score_against,
                "score_p1": score_p1,
                "score_p2": score_p2,
                "submitted_at": timezone.now().isoformat(),
            }

            if _latest_submission_for_side(side):
                raise ValueError("Result already submitted for this side. Contact admin for correction.")

            submission = MatchResultSubmission(
                match=match,
                submitted_by_user_id=access.get("user_id"),
                submitted_by_team_id=team_id,
                source=MatchResultSubmission.SOURCE_MANUAL,
            )

            submission.raw_result_payload = submission_payload
            submission.submitter_notes = note
            submission.status = MatchResultSubmission.STATUS_PENDING
            submission.source = MatchResultSubmission.SOURCE_MANUAL

            if proof_url:
                submission.proof_screenshot_url = proof_url
            if proof_file is not None:
                submission.proof_screenshot = proof_file

            # P3.6 — tag with the current game number in a BO3/BO5 series.
            best_of_sub = int(getattr(match, "best_of", 1) or 1)
            if best_of_sub > 1:
                games_played = len(list(getattr(match, "game_scores", None) or []))
                submission.game_number = games_played + 1  # 1-indexed current game
            else:
                submission.game_number = None

            proof_dropped = _save_tolerating_storage_outage(submission)
            if proof_dropped:
                proof_file = None  # no evidence stored: skip auto-OCR below
            submission._proof_dropped = proof_dropped

            # P3.1 — Auto-OCR: enqueue via Celery **worker** (not beat) after
            # save so the participant's HTTP response is never delayed.
            # Requires a running ``celery -A deltacrown worker`` process.
            # Without a worker the task queues in the broker and will run
            # when a worker comes online. Manual Scan Evidence always works
            # regardless of worker status (synchronous path in ocr_pipeline).
            if proof_file is not None or proof_url:
                try:
                    from apps.tournaments.tasks.evidence_cleanup import (
                        run_ocr_and_compare_task,
                    )
                    result = run_ocr_and_compare_task.delay(submission.id)
                    logger.info(
                        "Auto-OCR queued submission=%s task_id=%s "
                        "(requires celery worker, not beat)",
                        submission.id,
                        getattr(result, "id", "unknown"),
                    )
                except Exception as _enqueue_err:
                    # Worker unavailable or broker down — graceful degradation.
                    # Participant submission still saved; admin can use manual
                    # Scan Evidence button in the TOC Evidence tab.
                    logger.warning(
                        "Auto-OCR enqueue failed submission=%s err=%s "
                        "— manual Scan Evidence available via TOC",
                        submission.id, _enqueue_err,
                    )

            return submission

        changed = False
        message = "Workflow updated."

        if action in {"presence_ping", "sync_presence"}:
            if actor_side not in (1, 2):
                raise ValueError("Unable to resolve acting side for presence update.")

            presence = _safe_dict(workflow.get("presence"))
            row = _safe_dict(presence.get(str(actor_side)))

            next_status = str(payload.get("status") or "online").strip().lower()
            if next_status not in {"online", "away"}:
                next_status = "online"

            now_iso = timezone.now().isoformat()
            row["user_id"] = access.get("user_id")
            row["status"] = next_status
            row["last_seen"] = now_iso
            presence[str(actor_side)] = row
            workflow["presence"] = presence

            changed = True
            message = "Presence updated."

        elif action == "coin_toss":
            _assert_checkin_gate(setup_phase=True)
            if mode != "veto":
                raise ValueError("Coin toss is available only for Valorant veto pipeline.")
            if "coin_toss" not in phase_order:
                raise ValueError("Coin toss is disabled by lobby policy.")

            # Enforce who-can-flip per TOC Lobby Settings (`coin_toss_actor`).
            #   host  → only side 1 (default; staff override)
            #   either → either side may flip (or staff)
            #   staff → only staff/admin may flip
            try:
                t_config = getattr(match.tournament, "config", None) or {}
                lobby_cfg_runtime = t_config.get("lobby") if isinstance(t_config.get("lobby"), dict) else {}
                coin_actor_policy = str(lobby_cfg_runtime.get("coin_toss_actor", "host")).strip().lower()
            except Exception:
                coin_actor_policy = "host"
            if coin_actor_policy not in {"host", "either", "staff"}:
                coin_actor_policy = "host"

            if not is_staff:
                if coin_actor_policy == "staff":
                    raise ValueError("Coin toss is restricted to tournament staff for this match.")
                if coin_actor_policy == "host" and actor_side != 1:
                    raise ValueError("Only the host (Side 1) may flip the coin for this match.")
                if coin_actor_policy == "either" and actor_side not in (1, 2):
                    raise ValueError("Only match participants may flip the coin.")

            winner_side = self._parse_side(payload.get("winner_side"))
            if winner_side not in (1, 2):
                winner_side = random.choice([1, 2])

            toss = _safe_dict(workflow.get("coin_toss"))
            toss["winner_side"] = winner_side
            toss["performed_at"] = timezone.now().isoformat()
            workflow["coin_toss"] = toss

            if phase == "coin_toss":
                workflow["phase"] = _next_phase("coin_toss")
                # If the next phase is phase1 with veto, this is the first
                # moment a step is actually waiting on a participant — start
                # the timer now so the sweeper has something to time against.
                if str(workflow.get("phase")) == "phase1":
                    veto_state = _safe_dict(workflow.get("veto"))
                    if not veto_state.get("step_expires_at"):
                        veto_state["step_expires_at"] = _veto_step_expires_at(veto_state)
                        workflow["veto"] = veto_state

            changed = True
            message = f"Coin toss resolved. Side {winner_side} won first control."

        elif action == "veto_action":
            _assert_checkin_gate(setup_phase=True)
            if mode != "veto":
                raise ValueError("This match does not use map veto flow.")
            if str(workflow.get("phase")) == "coin_toss":
                workflow["phase"] = _next_phase("coin_toss")
            if str(workflow.get("phase")) != "phase1":
                raise ValueError("Veto actions are not available in the current phase.")
            if actor_side not in (1, 2):
                raise ValueError("Unable to resolve acting side for veto action.")

            item = str(payload.get("item") or "").strip()
            if not item:
                raise ValueError("Map selection is required.")

            veto = _safe_dict(workflow.get("veto"))
            sequence = veto.get("sequence")
            if not isinstance(sequence, list) or not sequence:
                # Defensive on-demand init for workflows that predate
                # _build_default_workflow seeding the timer fields.
                resolved_seq, resolved_time, resolved_auto = _resolve_veto_template(match, int(runtime["best_of"]))
                sequence = resolved_seq
                veto["sequence"] = sequence
                veto.setdefault("time_per_action_seconds", resolved_time)
                veto.setdefault("auto_random_on_timeout", resolved_auto)

            step = int(veto.get("step") or 0)
            if step >= len(sequence):
                raise ValueError("Veto sequence is already complete.")

            step_info = _safe_dict(sequence[step])
            expected_side = self._parse_side(step_info.get("side")) or 1
            expected_action = str(step_info.get("action") or "ban").strip().lower()
            if expected_action not in {"ban", "pick"}:
                expected_action = "ban"

            if actor_side != expected_side and not is_staff:
                raise ValueError("It is not your turn to act in veto.")

            pool = _safe_string_list(veto.get("pool")) or _safe_string_list(runtime.get("map_pool"))
            bans = _safe_string_list(veto.get("bans"))
            picks = _safe_string_list(veto.get("picks"))
            used = set(bans + picks)
            available = [token for token in pool if token not in used]

            if item not in available:
                raise ValueError("Selected map is not available.")

            if expected_action == "ban":
                bans.append(item)
            else:
                picks.append(item)
                veto["selected_map"] = item

            veto["bans"] = bans
            veto["picks"] = picks
            veto["step"] = step + 1
            veto["last_action"] = {
                "side": actor_side,
                "action": expected_action,
                "item": item,
                "at": timezone.now().isoformat(),
            }

            if not veto.get("selected_map") and veto["step"] >= len(sequence):
                remaining = [token for token in pool if token not in set(bans + picks)]
                if remaining:
                    veto["selected_map"] = remaining[0]
                    if remaining[0] not in picks:
                        picks.append(remaining[0])

            # P2.B — re-prime (or clear) the per-step timer. Returns None when
            # the sequence is complete; sweeper task skips matches with None.
            veto["step_expires_at"] = _veto_step_expires_at(veto)

            workflow["veto"] = veto

            selected_map = str(veto.get("selected_map") or "")
            if selected_map:
                workflow["phase"] = "lobby_setup" if "lobby_setup" in phase_order else _next_phase("phase1")
                credentials = _safe_dict(workflow.get("credentials"))
                if not str(credentials.get("map") or ""):
                    credentials["map"] = selected_map
                workflow["credentials"] = credentials
                lobby_info["map"] = str(credentials.get("map") or "")

            changed = True
            message = f"Veto updated: side {actor_side} {expected_action}ed {item}."

        elif action == "veto_force_advance":
            # Client-triggered fallback when the veto timer has expired but the
            # Celery sweeper hasn't run (e.g. beat is not running in this
            # environment). Any participant or staff can call this — server
            # validates that the timer is genuinely expired so it can't be
            # abused as an early skip.
            _assert_checkin_gate(setup_phase=True)
            if mode != "veto":
                raise ValueError("This match does not use map veto flow.")
            if str(workflow.get("phase")) != "phase1":
                raise ValueError("Veto auto-pick is not available in the current phase.")

            veto_state = _safe_dict(workflow.get("veto"))
            if not bool(veto_state.get("auto_random_on_timeout", True)):
                raise ValueError("Auto-pick is disabled for this match.")

            expires_iso = veto_state.get("step_expires_at")
            if not expires_iso:
                raise ValueError("Veto step has no active timer.")

            from django.utils.dateparse import parse_datetime as _parse_dt
            _expires_dt = _parse_dt(str(expires_iso))
            if _expires_dt and timezone.now() < _expires_dt:
                raise ValueError("Veto timer has not expired yet.")

            from apps.tournaments.tasks.veto_timeout import _auto_execute_one_step
            try:
                _auto_execute_one_step(match, workflow)
            except Exception as _auto_err:
                logger.warning("veto_force_advance failed match=%s err=%s", match.id, _auto_err)
                raise ValueError("Auto-pick failed. An admin will resolve this manually.")

            # Reflect any newly selected map into credentials/lobby info.
            veto_post = _safe_dict(workflow.get("veto"))
            selected_map = str(veto_post.get("selected_map") or "")
            if selected_map:
                workflow["phase"] = "lobby_setup" if "lobby_setup" in phase_order else _next_phase("phase1")
                credentials = _safe_dict(workflow.get("credentials"))
                if not str(credentials.get("map") or ""):
                    credentials["map"] = selected_map
                workflow["credentials"] = credentials
                lobby_info["map"] = selected_map

            changed = True
            message = "Auto-pick applied — veto step advanced."

        elif action == "direct_ready":
            _assert_checkin_gate(allow_direct_ready_action=True)
            if mode != "direct":
                raise ValueError("This match does not use direct setup flow.")
            if actor_side not in (1, 2):
                raise ValueError("Unable to resolve acting side for ready check.")

            ready_state = _safe_dict(workflow.get("direct_ready"))
            ready_state.setdefault("1", False)
            ready_state.setdefault("2", False)
            ready_state[str(actor_side)] = bool(payload.get("ready", True))
            workflow["direct_ready"] = ready_state

            match.participant1_checked_in = bool(ready_state.get("1"))
            match.participant2_checked_in = bool(ready_state.get("2"))

            if ready_state.get("1") and ready_state.get("2"):
                workflow["phase"] = "lobby_setup" if "lobby_setup" in phase_order else _next_phase("phase1")
                if match.state in (Match.SCHEDULED, Match.CHECK_IN):
                    match.state = Match.READY
            else:
                workflow["phase"] = "phase1"
                if match.state == Match.READY:
                    match.state = Match.CHECK_IN

            changed = True
            message = "Ready status updated."

        elif action == "save_credentials":
            _assert_checkin_gate(setup_phase=True)
            is_host_actor = actor_side == 1
            if not is_host_actor and not (is_staff and is_admin_mode):
                raise ValueError("Only the host (side 1) can broadcast lobby credentials.")

            credentials = _safe_dict(workflow.get("credentials"))
            schema_keys = _credential_schema_keys(runtime.get("credential_schema"))
            schema_key_set = set(schema_keys)

            # Reject payload keys that are not in the credential schema (anti-injection)
            submitted_keys = {
                k for k in payload.keys()
                if k not in ("action", "csrfmiddlewaretoken")
            }
            extra_keys = submitted_keys - schema_key_set
            if extra_keys:
                raise ValueError(
                    f"Unexpected credential fields rejected: {', '.join(sorted(extra_keys))}"
                )

            for key in schema_keys:
                if key in payload:
                    raw_value = str(payload.get(key) or "").strip()
                    if len(raw_value) > 500:
                        raise ValueError(
                            f"Credential field '{key}' exceeds maximum length (500 chars)."
                        )
                    credentials[key] = raw_value

            workflow["credentials"] = credentials

            lobby_info["lobby_code"] = str(credentials.get("lobby_code") or "")
            lobby_info["auto_created"] = False
            lobby_info["room_number"] = str(credentials.get("lobby_code") or "")
            lobby_info["code"] = str(credentials.get("lobby_code") or "")
            lobby_info["password"] = str(credentials.get("password") or "")
            lobby_info["map"] = str(credentials.get("map") or "")
            lobby_info["server"] = str(credentials.get("server") or "")
            lobby_info["game_mode"] = str(credentials.get("game_mode") or "")
            lobby_info["notes"] = str(credentials.get("notes") or "")

            # RP-fix — respect the configured setup gates. Previously
            # ``save_credentials`` unconditionally advanced phase to
            # ``lobby_setup`` from ``coin_toss``/``phase1``, which silently
            # SKIPPED the map veto. The host could share credentials before
            # the map was decided. Now we only advance when the prior gates
            # are actually satisfied.
            if phase == "lobby_setup":
                pass  # Already in correct phase, just save.
            elif is_staff and is_admin_mode:
                # Admin override path — staff may correct stuck lobbies.
                workflow["phase"] = "lobby_setup"
            elif phase == "coin_toss":
                # Must resolve toss first if it's part of the order.
                toss_resolved = self._parse_side(_safe_dict(workflow.get("coin_toss")).get("winner_side")) in (1, 2)
                # In a veto pipeline the next gate after toss is veto — still
                # block. In a direct pipeline (toss skipped or absent) we
                # auto-advance.
                if not toss_resolved and "coin_toss" in phase_order:
                    raise ValueError("Resolve the coin toss before sharing lobby credentials.")
                # Toss done; check the next gate.
                if mode == "veto" and "phase1" in phase_order:
                    raise ValueError("Complete map veto before sharing lobby credentials.")
                workflow["phase"] = "lobby_setup"
            elif phase == "phase1":
                # phase1 is the meta-phase for veto / draft / direct setup.
                veto_state = _safe_dict(workflow.get("veto"))
                veto_done = bool(veto_state.get("selected_map"))
                ready_state = _safe_dict(workflow.get("direct_ready"))
                direct_ready_done = bool(ready_state.get("1")) and bool(ready_state.get("2"))
                if mode == "veto" and not veto_done:
                    raise ValueError("Complete map veto before sharing lobby credentials.")
                if mode == "direct" and not direct_ready_done:
                    raise ValueError("Both participants must mark Ready before sharing lobby credentials.")
                workflow["phase"] = "lobby_setup"
            else:
                raise ValueError("Credentials can only be saved during lobby setup phases.")

            changed = True
            message = "Host broadcasted lobby credentials."

        elif action == "start_live":
            _assert_checkin_gate()
            if actor_side not in (1, 2) and not is_staff:
                raise ValueError("Only participants or staff can start the live phase.")

            # Ensure lobby credentials exist before going live (unless admin override)
            credentials = _safe_dict(workflow.get("credentials"))
            if not public_lobby_info({**lobby_info, "lobby_code": credentials.get("lobby_code") or ""}).get("lobby_code") and not is_admin_mode:
                raise ValueError("Lobby credentials must be shared before starting the match.")

            # Time gate: participants cannot start the match before scheduled kickoff.
            # Setup actions (toss, veto, credentials) are still allowed during the
            # pre-match lobby window so teams can prepare ahead of time.
            scheduled_time = getattr(match, "scheduled_time", None)
            if scheduled_time and timezone.now() < scheduled_time and not is_admin_mode:
                raise ValueError("Match cannot start until the scheduled kickoff time.")

            workflow["phase"] = "live"
            if match.state in (Match.SCHEDULED, Match.CHECK_IN, Match.READY, Match.PENDING_RESULT):
                match.state = Match.LIVE
            if not match.started_at:
                match.started_at = timezone.now()

            changed = True
            message = "Match marked live."

        elif action == "start_results":
            if actor_side not in (1, 2) and not is_staff:
                raise ValueError("Only participants or staff can advance to the results phase.")
            current_phase = str(workflow.get("phase") or "").lower()
            if current_phase not in ("live",) and not is_staff:
                raise ValueError("Results phase can only be entered from the live phase.")

            workflow["phase"] = "results"
            if match.state == Match.LIVE:
                match.state = Match.PENDING_RESULT

            changed = True
            message = "Match advancing to result submission."

        elif action == "submit_result":
            if actor_side not in (1, 2):
                raise ValueError("Only participating sides can submit results.")

            # P2.C verification — terminal-state guard. A completed / forfeited
            # / cancelled / disputed match must reject new submissions
            # regardless of series state.
            if match.state in (Match.COMPLETED, Match.CANCELLED, Match.FORFEIT, Match.DISPUTED):
                raise ValueError("Match is already complete. No further results accepted.")

            # P2.C verification — for BO3/BO5, only a PENDING submission from
            # this side blocks. Once a game's submissions transition to
            # CONFIRMED/FINALIZED (mirror resolved, game recorded), the side
            # is free to submit for the next game. For BO1 this is identical
            # to the legacy behaviour because BO1 never leaves CONFIRMED until
            # FINALIZED, and both are non-PENDING.
            _latest_active = _latest_submission_for_side(actor_side)
            if _latest_active and _latest_active.status == MatchResultSubmission.STATUS_PENDING:
                raise ValueError("Result already submitted. You cannot edit it. Contact admin for correction.")

            score_for = self._parse_int(payload.get("score_for"), "score_for")
            score_against = self._parse_int(payload.get("score_against"), "score_against")
            note = str(payload.get("note") or "").strip()
            proof_url = str(payload.get("proof_screenshot_url") or payload.get("evidence_url") or "").strip()
            proof_file = files.get("proof") or files.get("proof_file") or files.get("evidence")
            require_match_evidence = bool(policy_effective.get("require_match_evidence"))

            if require_match_evidence and proof_file is None:
                raise ValueError("Evidence image is required before submitting a result.")

            if proof_file is not None:
                content_type = str(getattr(proof_file, "content_type", "") or "").lower()
                if content_type and not content_type.startswith("image/"):
                    raise ValueError("Only image files are allowed for proof upload.")
                if int(getattr(proof_file, "size", 0) or 0) > 10 * 1024 * 1024:
                    raise ValueError("Proof image exceeds 10MB limit.")

            stats_mode = _player_stats_mode(match.tournament)
            player_stats = _player_stats_from_payload(payload.get("stats")) if stats_mode != "off" else None
            if stats_mode == "required" and not player_stats:
                raise ValueError("Add the full-time match stats before submitting the result.")

            submission = _persist_side_submission(
                side=actor_side,
                score_for=score_for,
                score_against=score_against,
                note=note,
                proof_file=proof_file,
                proof_url=proof_url,
            )

            if player_stats:
                submission.raw_result_payload = {**(submission.raw_result_payload or {}), "stats": player_stats}
                submission.save(update_fields=["raw_result_payload"])
                _merge_player_stats(lobby_info, actor_side, player_stats, access.get("user_id"))

            submissions = _safe_dict(workflow.get("result_submissions"))
            submissions.setdefault("1", None)
            submissions.setdefault("2", None)
            submissions[str(actor_side)] = _serialize_side_submission(submission, actor_side)
            workflow["result_submissions"] = submissions
            workflow["phase"] = "results"
            workflow["result_status"] = "pending"

            if match.state in (Match.SCHEDULED, Match.CHECK_IN, Match.READY, Match.LIVE):
                match.state = Match.PENDING_RESULT

            side_1 = submissions.get("1")
            side_2 = submissions.get("2")

            if isinstance(side_1, dict) and isinstance(side_2, dict):
                mirrored = (
                    int(side_1.get("score_for", -1)) == int(side_2.get("score_against", -2))
                    and int(side_1.get("score_against", -1)) == int(side_2.get("score_for", -2))
                )

                sub_1 = _latest_submission_for_side(1)
                sub_2 = _latest_submission_for_side(2)

                # Required evidence that never got stored (storage outage) must not be skipped by matching scores:
                # hold for organizer approval instead of auto-finalizing.
                evidence_hold = mirrored and _evidence_missing(require_match_evidence, sub_1, sub_2)
                if evidence_hold:
                    mirrored = False

                if mirrored:
                    p1_score = int(side_1.get("score_for", 0))
                    p2_score = int(side_1.get("score_against", 0))
                    best_of = int(getattr(match, "best_of", 1) or 1)

                    # ─── P2.C — BO3/BO5 per-game progression ─────────────
                    # When best_of > 1, the mirrored submission represents
                    # ONE game in the series, not a whole match. Append to
                    # match.game_scores via the canonical helper, then either
                    # advance to the next game or finalize the series.
                    if best_of > 1:
                        if p1_score == p2_score:
                            raise ValueError(
                                "Individual games in a series cannot end in a draw."
                            )
                        game_winner = 1 if p1_score > p2_score else 2
                        # Confirm the per-game submission rows so OCR / dispute
                        # paths in P3 can attribute evidence to a specific game.
                        for side_sub in (sub_1, sub_2):
                            if not side_sub:
                                continue
                            side_sub.status = MatchResultSubmission.STATUS_CONFIRMED
                            side_sub.confirmed_at = timezone.now()
                            side_sub.confirmed_by_user_id = access.get("user_id")
                            side_sub.save(update_fields=["status", "confirmed_at", "confirmed_by_user"])
                        series_view = _record_series_game(
                            match,
                            workflow,
                            p1_score=p1_score,
                            p2_score=p2_score,
                            winner_slot=game_winner,
                        )
                        wins_needed = int(series_view["wins_needed"])
                        p1_wins = int(series_view["p1_wins"])
                        p2_wins = int(series_view["p2_wins"])

                        if p1_wins >= wins_needed or p2_wins >= wins_needed:
                            # Series complete — series score = game wins per side.
                            match.participant1_score = p1_wins
                            match.participant2_score = p2_wins
                            winner_side = 1 if p1_wins > p2_wins else 2
                            match.winner_id = (
                                match.participant1_id if winner_side == 1 else match.participant2_id
                            )
                            match.loser_id = (
                                match.participant2_id if winner_side == 1 else match.participant1_id
                            )
                            match.state = Match.COMPLETED
                            if not match.completed_at:
                                match.completed_at = timezone.now()
                            for side_sub in (sub_1, sub_2):
                                if not side_sub:
                                    continue
                                side_sub.status = MatchResultSubmission.STATUS_FINALIZED
                                side_sub.finalized_at = timezone.now()
                                side_sub.save(update_fields=["status", "finalized_at"])
                            workflow["result_status"] = "verified"
                            workflow["phase"] = "completed"
                            workflow["final_result"] = {
                                "participant1_score": p1_wins,
                                "participant2_score": p2_wins,
                                "winner_side": winner_side,
                                "series_winner_slot": winner_side,
                                "games": list(series_view.get("games") or []),
                                "verified_at": timezone.now().isoformat(),
                            }
                            message = (
                                f"Series complete — side {winner_side} wins "
                                f"{p1_wins}-{p2_wins}."
                            )
                        else:
                            # Game recorded; advance to next game.
                            _reset_workflow_for_next_game(workflow, series_view)
                            # Series continues — overall match stays in
                            # PENDING_RESULT/LIVE depending on prior state.
                            if match.state == Match.PENDING_RESULT:
                                match.state = Match.LIVE
                            message = (
                                f"Game {len(series_view['games'])} recorded "
                                f"({p1_wins}-{p2_wins} series). Next map: "
                                f"{series_view.get('current_map') or 'pending veto'}."
                            )
                        # BO3+ branch is fully handled — fall through to the
                        # common tail at the bottom of the handler (which sets
                        # changed=True semantics and finalizes lobby_info).
                        changed = True
                    else:
                        # ─── BO1 path (unchanged behavior, wrapped in else) ───
                        match.participant1_score = p1_score
                        match.participant2_score = p2_score

                        if p1_score == p2_score:
                            draw_allowed = _draws_allowed_for_match(match)
                            match.winner_id = None
                            match.loser_id = None

                            if draw_allowed:
                                match.state = Match.COMPLETED
                                if not match.completed_at:
                                    match.completed_at = timezone.now()

                                for side_sub in (sub_1, sub_2):
                                    if not side_sub:
                                        continue
                                    side_sub.status = MatchResultSubmission.STATUS_FINALIZED
                                    side_sub.confirmed_at = timezone.now()
                                    side_sub.confirmed_by_user_id = access.get("user_id")
                                    side_sub.finalized_at = timezone.now()
                                    side_sub.save(
                                        update_fields=[
                                            "status",
                                            "confirmed_at",
                                            "confirmed_by_user",
                                            "finalized_at",
                                        ]
                                    )

                                workflow["result_status"] = "verified_draw"
                                workflow["phase"] = "completed"
                                workflow["final_result"] = {
                                    "participant1_score": p1_score,
                                    "participant2_score": p2_score,
                                    "winner_side": 0,
                                    "result_mode": "draw",
                                    "verified_at": timezone.now().isoformat(),
                                }
                                message = "Result verified as draw."
                            else:
                                for side_sub in (sub_1, sub_2):
                                    if not side_sub:
                                        continue
                                    side_sub.status = MatchResultSubmission.STATUS_CONFIRMED
                                    side_sub.confirmed_at = timezone.now()
                                    side_sub.confirmed_by_user_id = access.get("user_id")
                                    side_sub.save(update_fields=["status", "confirmed_at", "confirmed_by_user"])

                                workflow["result_status"] = "tie_pending_review"
                                workflow["phase"] = "results"
                                match.state = Match.PENDING_RESULT
                                workflow["final_result"] = None
                                message = "Scores match but ended tied. Staff review required."
                        else:
                            winner_side = 1 if p1_score > p2_score else 2
                            winner_id = match.participant1_id if winner_side == 1 else match.participant2_id
                            loser_id = match.participant2_id if winner_side == 1 else match.participant1_id

                            match.winner_id = winner_id
                            match.loser_id = loser_id
                            match.state = Match.COMPLETED
                            if not match.completed_at:
                                match.completed_at = timezone.now()

                            for side_sub in (sub_1, sub_2):
                                if not side_sub:
                                    continue
                                side_sub.status = MatchResultSubmission.STATUS_FINALIZED
                                side_sub.confirmed_at = timezone.now()
                                side_sub.confirmed_by_user_id = access.get("user_id")
                                side_sub.finalized_at = timezone.now()
                                side_sub.save(
                                    update_fields=[
                                        "status",
                                        "confirmed_at",
                                        "confirmed_by_user",
                                        "finalized_at",
                                    ]
                                )

                            workflow["result_status"] = "verified"
                            workflow["phase"] = "completed"
                            workflow["final_result"] = {
                                "participant1_score": p1_score,
                                "participant2_score": p2_score,
                                "winner_side": winner_side,
                                "verified_at": timezone.now().isoformat(),
                            }
                            message = "Result verified and match completed."
                else:
                    for side_sub in (sub_1, sub_2):
                        if not side_sub:
                            continue
                        side_sub.status = MatchResultSubmission.STATUS_DISPUTED
                        side_sub.confirmed_at = timezone.now()
                        side_sub.confirmed_by_user_id = access.get("user_id")
                        side_sub.save(update_fields=["status", "confirmed_at", "confirmed_by_user"])

                    # Put it in the organizer's dispute queue: players cannot resubmit, only staff can settle it.
                    if not DisputeRecord.objects.filter(submission__match=match, status__in=[
                            DisputeRecord.OPEN, DisputeRecord.UNDER_REVIEW, DisputeRecord.ESCALATED]).exists():
                        DisputeRecord.objects.create(
                            submission=sub_2 or sub_1, opened_by_user_id=access.get("user_id"),
                            reason_code=(DisputeRecord.REASON_OTHER if evidence_hold
                                         else DisputeRecord.REASON_SCORE_MISMATCH),
                            description=("Scores match, but required result evidence is missing (upload unavailable). "
                                         "Organizer must verify before the result counts." if evidence_hold
                                         else "The two players reported different scores."))

                    workflow["result_status"] = "mismatch"
                    workflow["phase"] = "results"
                    match.state = Match.PENDING_RESULT
                    message = ("Scores match. Required evidence is missing, so an organizer must approve the result."
                               if evidence_hold else "Score mismatch detected. Awaiting staff resolution.")

            if getattr(submission, "_proof_dropped", False):
                message = f"{message} {origin.UPLOAD_UNAVAILABLE}"
            changed = True

        elif action == "admin_override_result":
            if not is_staff or not access.get("admin_mode"):
                raise ValueError("Admin mode is required for score override.")

            p1_score = self._parse_int(payload.get("participant1_score"), "participant1_score")
            p2_score = self._parse_int(payload.get("participant2_score"), "participant2_score")
            if not match.participant1_id or not match.participant2_id:
                raise ValueError("Both participants must be assigned before recording a result.")
            if match.state == Match.CANCELLED:
                raise ValueError("A cancelled match cannot receive an official result.")
            reason = str(payload.get("note") or "").strip()
            if not reason:
                raise ValueError("Enter an audit reason for recording the official result.")
            if len(reason) > 1000:
                raise ValueError("The audit reason must be 1000 characters or fewer.")
            from apps.tournaments.services.dispute_service import DisputeService
            if match.state == Match.COMPLETED and (p1_score, p2_score) == (
                match.participant1_score, match.participant2_score,
            ):
                DisputeService.close_score_mismatch(match, access["user_id"], reason)
                return False, "The official result is already recorded."
            if p1_score == p2_score and not _draws_allowed_for_match(match):
                raise ValueError("This fixture requires a winner. Record the deciding score or use Match Manager.")
            from apps.tournaments.services.match_service import MatchService
            proposed_winner = (
                match.participant1_id if p1_score > p2_score
                else match.participant2_id if p2_score > p1_score else None
            )
            blocked = MatchService.winner_correction_block_reason(match, match.winner_id, proposed_winner)
            if blocked:
                raise ValueError(blocked)

            # ─── P2.C — Series-aware admin override ───────────────────────
            # For BO3/BO5 the override takes ``p1_score`` / ``p2_score`` as
            # SERIES WINS (not per-game). We don't backfill game_scores —
            # the admin is intentionally short-circuiting series progression
            # (typical use: opponent forfeited mid-series, dispute resolved
            # in favour of one side). Existing match.game_scores entries are
            # preserved so P3 OCR/dispute review can still inspect what was
            # played up to the override point.
            best_of_for_override = int(getattr(match, "best_of", 1) or 1)
            if best_of_for_override > 1:
                if p1_score == p2_score:
                    raise ValueError("Series cannot end in a draw.")
                if p1_score < 0 or p2_score < 0:
                    raise ValueError("Series wins must be non-negative.")
                wins_needed_override = _wins_needed_for(best_of_for_override)
                if max(p1_score, p2_score) < wins_needed_override:
                    raise ValueError(
                        f"Series winner needs at least {wins_needed_override} wins for BO{best_of_for_override}."
                    )
                if p1_score + p2_score > best_of_for_override:
                    raise ValueError(
                        f"Combined wins ({p1_score}+{p2_score}={p1_score + p2_score}) "
                        f"exceeds BO{best_of_for_override}."
                    )
                winner_side = 1 if p1_score > p2_score else 2
                match.participant1_score = p1_score
                match.participant2_score = p2_score
                match.winner_id = (
                    match.participant1_id if winner_side == 1 else match.participant2_id
                )
                match.loser_id = (
                    match.participant2_id if winner_side == 1 else match.participant1_id
                )
                match.state = Match.COMPLETED
                if not match.completed_at:
                    match.completed_at = timezone.now()
                workflow["result_status"] = "admin_overridden"
                workflow["phase"] = "completed"
                workflow["final_result"] = {
                    "participant1_score": p1_score,
                    "participant2_score": p2_score,
                    "winner_side": winner_side,
                    "series_winner_slot": winner_side,
                    "games": list(getattr(match, "game_scores", None) or []),
                    "verified_at": timezone.now().isoformat(),
                }
                # Mark any open submissions as finalized for audit trail.
                latest_submissions = MatchResultSubmission.objects.filter(
                    match=match,
                ).order_by("-submitted_at")[:8]
                for existing in latest_submissions:
                    existing.status = MatchResultSubmission.STATUS_FINALIZED
                    existing.confirmed_at = timezone.now()
                    existing.confirmed_by_user_id = access.get("user_id")
                    existing.finalized_at = timezone.now()
                    existing.save(
                        update_fields=[
                            "status",
                            "confirmed_at",
                            "confirmed_by_user",
                            "finalized_at",
                        ]
                    )
                MatchResultSubmission.objects.create(
                    match=match,
                    submitted_by_user_id=access.get("user_id"),
                    submitted_by_team_id=None,
                    raw_result_payload={
                        "score_p1": p1_score,
                        "score_p2": p2_score,
                        "admin_override": True,
                        "series_override": True,
                        "best_of": best_of_for_override,
                        "resolved_at": timezone.now().isoformat(),
                    },
                    submitter_notes=reason,
                    status=MatchResultSubmission.STATUS_FINALIZED,
                    source=MatchResultSubmission.SOURCE_ADMIN_OVERRIDE,
                    confirmed_at=timezone.now(),
                    confirmed_by_user_id=access.get("user_id"),
                    finalized_at=timezone.now(),
                )
                message = (
                    f"Series override finalized: side {winner_side} wins {p1_score}-{p2_score}."
                )
                changed = True
                # Skip the BO1 admin-override block below.
                _bo1_override_skip = True
            else:
                _bo1_override_skip = False

            if not _bo1_override_skip:
                # ─── BO1 admin override (unchanged behaviour, indented) ───
                match.participant1_score = p1_score
                match.participant2_score = p2_score

                if p1_score == p2_score:
                    match.winner_id = None
                    match.loser_id = None
                    draw_allowed = _draws_allowed_for_match(match)

                    if draw_allowed:
                        match.state = Match.COMPLETED
                        if not match.completed_at:
                            match.completed_at = timezone.now()
                        workflow["result_status"] = "admin_overridden_draw"
                        workflow["phase"] = "completed"
                        workflow["final_result"] = {
                            "participant1_score": p1_score,
                            "participant2_score": p2_score,
                            "winner_side": 0,
                            "result_mode": "draw",
                            "verified_at": timezone.now().isoformat(),
                        }
                        message = "Admin override finalized as draw result."
                    else:
                        match.state = Match.PENDING_RESULT
                        workflow["result_status"] = "admin_tie_pending_review"
                        workflow["phase"] = "results"
                        workflow["final_result"] = None
                        message = "Admin override saved as tied score."
                else:
                    winner_side = 1 if p1_score > p2_score else 2
                    match.winner_id = match.participant1_id if winner_side == 1 else match.participant2_id
                    match.loser_id = match.participant2_id if winner_side == 1 else match.participant1_id
                    match.state = Match.COMPLETED
                    if not match.completed_at:
                        match.completed_at = timezone.now()
                    workflow["result_status"] = "admin_overridden"
                    workflow["phase"] = "completed"
                    workflow["final_result"] = {
                        "participant1_score": p1_score,
                        "participant2_score": p2_score,
                        "winner_side": winner_side,
                        "verified_at": timezone.now().isoformat(),
                    }
                    message = "Admin override finalized the match result."

                submission_status = (
                    MatchResultSubmission.STATUS_CONFIRMED
                    if p1_score == p2_score and match.state != Match.COMPLETED
                    else MatchResultSubmission.STATUS_FINALIZED
                )

                latest_submissions = MatchResultSubmission.objects.filter(match=match, is_archived=False).order_by("-submitted_at")[:8]
                for existing in latest_submissions:
                    existing.status = submission_status
                    existing.confirmed_at = timezone.now()
                    existing.confirmed_by_user_id = access.get("user_id")
                    if submission_status == MatchResultSubmission.STATUS_FINALIZED:
                        existing.finalized_at = timezone.now()
                    existing.save(
                        update_fields=[
                            "status",
                            "confirmed_at",
                            "confirmed_by_user",
                            "finalized_at",
                        ]
                    )

                MatchResultSubmission.objects.create(
                    match=match,
                    submitted_by_user_id=access.get("user_id"),
                    submitted_by_team_id=None,
                    raw_result_payload={
                        "score_p1": p1_score,
                        "score_p2": p2_score,
                        "admin_override": True,
                        "resolved_at": timezone.now().isoformat(),
                    },
                    submitter_notes=reason,
                    status=submission_status,
                    source=MatchResultSubmission.SOURCE_ADMIN_OVERRIDE,
                    confirmed_at=timezone.now(),
                    confirmed_by_user_id=access.get("user_id"),
                    finalized_at=timezone.now() if submission_status == MatchResultSubmission.STATUS_FINALIZED else None,
                )

                changed = True

            if match.state == Match.COMPLETED:
                DisputeService.close_score_mismatch(match, access["user_id"], reason)

        elif action == "advance_phase":
            if not is_staff or not access.get("admin_mode"):
                raise ValueError("Admin mode is required for forced phase transitions.")
            next_phase = str(payload.get("phase") or "").strip().lower()
            if next_phase not in phase_order:
                raise ValueError("Invalid phase value.")
            if next_phase == "completed":
                raise ValueError("Record an official result to complete the match.")
            if match.state in {Match.COMPLETED, Match.FORFEIT, Match.CANCELLED}:
                raise ValueError("The workflow of a finished match cannot advance.")
            workflow["phase"] = next_phase
            changed = True
            message = f"Phase moved to {next_phase}."

        elif action == "system_announcement":
            if not is_staff or not access.get("admin_mode"):
                raise ValueError("Admin mode is required for system announcements.")

            announcement = str(payload.get("message") or payload.get("text") or "").strip()
            if not announcement:
                raise ValueError("Announcement message is required.")
            if len(announcement) > 280:
                raise ValueError("Announcement cannot exceed 280 characters.")

            rows = _safe_list(workflow.get("announcements"))
            rows.append(
                {
                    "message": announcement,
                    "by_user_id": access.get("user_id"),
                    "at": timezone.now().isoformat(),
                }
            )
            workflow["announcements"] = rows[-30:]

            changed = True
            message = f"System announcement: {announcement}"

        else:
            raise ValueError("Unsupported action.")

        if str(workflow.get("phase") or "") not in phase_order:
            workflow["phase"] = _phase_for_match_state(match, phase_order)

        workflow["phase_order"] = list(phase_order)
        workflow["phase1_kind"] = str(runtime.get("phase1_kind") or workflow.get("phase1_kind") or "none")
        workflow["policy"] = _safe_dict(runtime.get("policy"))
        workflow["check_in_window"] = _safe_dict(runtime.get("check_in_window"))
        lobby_info[WORKFLOW_KEY] = workflow

        return changed, message
