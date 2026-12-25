"""
TOC Sprint 10G — Settings & Configuration Service (1:1 Database Parity)

Provides organizer-level operations for:
  - Tournament basic settings (name, dates, capacity, prizes, etc.)
  - Media & uploads (banner, thumbnail, rules_pdf, terms_pdf)
  - Venue settings (conditional on tournament mode)
  - Entry fees & refund policy
  - Payment method CRUD (TournamentPaymentMethod)
  - Rules & Terms
  - Feature toggles (check-in, seeding, live updates, certificates, challenges, fan voting)
  - Social & contact links
  - SEO & metadata
  - Game match configuration (format, scoring rules)
  - Map pool management (CRUD, reorder)
  - Veto session management
  - Server region management
  - Rulebook versioning & consent
  - BR scoring matrix
"""

from __future__ import annotations

import logging
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from deltacrown.branding import BRAND
from apps.common.validators import validate_image_upload
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator, validate_email
from django.db import transaction
from django.utils.dateparse import parse_datetime
from django.utils import timezone

from apps.tournaments.models import Bracket, GroupStage, Match, Registration, Tournament
from apps.tournaments.models.form_configuration import TournamentFormConfiguration
from apps.tournaments.models.game_config import (
    BRScoringMatrix,
    GameMatchConfig,
    MapPoolEntry,
    MatchVetoSession,
    RulebookConsent,
    RulebookVersion,
    ServerRegion,
)
from apps.tournaments.models.payment_config import TournamentPaymentMethod
from apps.tournaments.services import passport_policy, quick_join_service
from apps.tournaments.services.group_stage_service import GroupStageService
from apps.tournaments.services.public_presentation import public_description
from apps.tournaments.services.match_settings import fields_for
from apps.tournaments.services.rich_text import RICH_TEXT_FIELDS, clean_rich_text_source, render_rich_text
from apps.tournaments.services.lobby_policy_profile import (
    apply_lobby_policy_capabilities,
    clamp_lobby_round_overrides,
    resolve_lobby_game_profile,
)

logger = logging.getLogger("toc.settings")


def _parse_settings_datetime(value):
    if not value:
        return None
    try:
        return parse_datetime(str(value))
    except ValueError:
        return None


def _event_timezone(name):
    try:
        return ZoneInfo(str(name) if name else 'Asia/Dhaka')
    except (ZoneInfoNotFoundError, ValueError):
        # Legacy rows may predate validation of the stored timezone.
        return ZoneInfo('Asia/Dhaka')


class TOCSettingsService:
    """All read/write operations for the Settings & Config tab."""

    LOBBY_POLICY_CONFIG_KEY = "lobby_policy"
    LOBBY_POLICY_OVERRIDE_FIELDS = {
        "require_check_in",
        "require_coin_toss",
        "require_map_veto",
    }

    OFFICIAL_SOCIAL_DEFAULTS = {
        "social_facebook": BRAND["social"]["facebook"],
        "social_discord": "https://discord.gg/UaHRC8Cd",
        "social_youtube": "",  # no verified official YouTube channel; an empty default hides the link
        "social_instagram": BRAND["social"]["instagram"],
        "contact_phone": "+8801789560202",
        "social_website": "https://ownlobby.com",
    }

    CATEGORY_LABELS = {
        "FPS": "First-Person Shooter",
        "MOBA": "MOBA",
        "BR": "Battle Royale",
        "SPORTS": "Sports Simulation",
        "FIGHTING": "Fighting",
        "STRATEGY": "Strategy",
        "CCG": "Card Game",
        "OTHER": "Other",
    }

    GAME_TYPE_LABELS = {
        "TEAM_VS_TEAM": "Team vs Team",
        "1V1": "1 vs 1",
        "BATTLE_ROYALE": "Battle Royale",
        "FREE_FOR_ALL": "Free For All",
    }

    MATCH_CONFIG_SCHEMA_VERSION = "1.0"
    MATCH_CONFIG_META_KEYS = {
        "game_key",
        "schema_version",
        "values",
        "fields",
        "veto_sequence",
    }

    @staticmethod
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

    @staticmethod
    def _safe_json_dict(value: Any) -> dict[str, Any]:
        if isinstance(value, dict):
            return dict(value)
        return {}

    @staticmethod
    def _canonical_match_game_key(game: Any) -> str:
        token = str(getattr(game, "slug", "") or "").strip().lower()
        if not token:
            return ""
        if "efootball" in token or token == "pes":
            return "efootball"
        if "valorant" in token:
            return "valorant"
        return token

    @staticmethod
    def _normalize_match_settings_payload(tournament: Tournament, raw_settings: Any) -> dict[str, Any]:
        payload = TOCSettingsService._safe_json_dict(raw_settings)

        values = payload.get("values")
        if not isinstance(values, dict):
            values = payload.get("fields")
        if isinstance(values, dict):
            normalized_values = dict(values)
        else:
            normalized_values = {
                key: value
                for key, value in payload.items()
                if key not in TOCSettingsService.MATCH_CONFIG_META_KEYS
            }

        game_key = str(
            payload.get("game_key")
            or TOCSettingsService._canonical_match_game_key(getattr(tournament, "game", None))
            or ""
        ).strip().lower()

        schema_version = str(payload.get("schema_version") or TOCSettingsService.MATCH_CONFIG_SCHEMA_VERSION).strip()
        if not schema_version:
            schema_version = TOCSettingsService.MATCH_CONFIG_SCHEMA_VERSION

        normalized = dict(payload)
        normalized["game_key"] = game_key
        normalized["schema_version"] = schema_version
        normalized["values"] = normalized_values
        normalized.pop("fields", None)
        return normalized

    @staticmethod
    def _merge_match_settings(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
        merged = dict(existing)
        incoming_dict = TOCSettingsService._safe_json_dict(incoming)

        for key, value in incoming_dict.items():
            if key in {"values", "fields"} and isinstance(value, dict):
                current_values = TOCSettingsService._safe_json_dict(merged.get("values"))
                current_values.update(value)
                merged["values"] = current_values
                merged.pop("fields", None)
                continue
            merged[key] = value

        return merged

    @staticmethod
    def _lobby_capabilities_for_tournament(tournament: Tournament) -> dict[str, Any]:
        return resolve_lobby_game_profile(getattr(tournament, "game", None))

    @staticmethod
    def _serialize_lobby_capabilities(capabilities: dict[str, Any]) -> dict[str, Any]:
        return {
            "phase_mode": str(capabilities.get("phase_mode") or "veto"),
            "supports_coin_toss": bool(capabilities.get("supports_coin_toss", True)),
            "supports_map_veto": bool(capabilities.get("supports_map_veto", True)),
            "canonical_game_key": str(capabilities.get("canonical_game_key") or ""),
            "reference": str(capabilities.get("reference") or ""),
        }

    @staticmethod
    def _normalize_lobby_round_overrides(
        raw_overrides: Any,
        *,
        capabilities: dict[str, Any] | None = None,
    ) -> dict[str, dict[str, bool]]:
        """Normalize round override payload into {"1": {flag: bool}} shape."""
        if not isinstance(raw_overrides, dict):
            return {}

        normalized: dict[str, dict[str, bool]] = {}
        for raw_round, raw_flags in raw_overrides.items():
            round_key = str(raw_round or "").strip()
            if not round_key:
                continue

            if round_key != "*":
                try:
                    if int(round_key) < 1:
                        continue
                except (TypeError, ValueError):
                    continue

            if not isinstance(raw_flags, dict):
                continue

            flag_row: dict[str, bool] = {}
            for field in TOCSettingsService.LOBBY_POLICY_OVERRIDE_FIELDS:
                if field in raw_flags:
                    flag_row[field] = TOCSettingsService._coerce_bool(raw_flags.get(field), default=False)

            if flag_row:
                normalized[round_key] = flag_row

        if capabilities is not None:
            normalized = clamp_lobby_round_overrides(normalized, capabilities)

        return normalized

    @staticmethod
    def _get_lobby_policy_config(tournament: Tournament) -> dict[str, Any]:
        config = tournament.config if isinstance(tournament.config, dict) else {}
        raw_policy = config.get(TOCSettingsService.LOBBY_POLICY_CONFIG_KEY)
        if not isinstance(raw_policy, dict):
            raw_policy = {}

        capabilities = TOCSettingsService._lobby_capabilities_for_tournament(tournament)
        checkin_cfg = config.get("checkin") if isinstance(config.get("checkin"), dict) else {}

        defaults = {
            "require_check_in": TOCSettingsService._coerce_bool(getattr(tournament, "enable_check_in", False), default=False),
            "require_coin_toss": bool(capabilities.get("default_require_coin_toss", True)),
            "require_map_veto": bool(capabilities.get("default_require_map_veto", True)),
        }

        flags = apply_lobby_policy_capabilities(
            {
                "require_check_in": TOCSettingsService._coerce_bool(raw_policy.get("require_check_in"), defaults["require_check_in"]),
                "require_coin_toss": TOCSettingsService._coerce_bool(raw_policy.get("require_coin_toss"), defaults["require_coin_toss"]),
                "require_map_veto": TOCSettingsService._coerce_bool(raw_policy.get("require_map_veto"), defaults["require_map_veto"]),
            },
            capabilities,
        )
        require_match_evidence = TOCSettingsService._coerce_bool(
            raw_policy.get("require_match_evidence"),
            default=False,
        )

        # credential_policy controls who sets lobby credentials.
        # Values: "host" (default), "organizer", "staff"
        raw_cred_policy = str(raw_policy.get("credential_policy") or "host").strip().lower()
        if raw_cred_policy not in {"host", "organizer", "staff"}:
            raw_cred_policy = "host"

        return {
            "require_check_in": bool(flags.get("require_check_in")),
            "require_coin_toss": bool(flags.get("require_coin_toss")),
            "require_map_veto": bool(flags.get("require_map_veto")),
            "require_match_evidence": require_match_evidence,
            "credential_policy": raw_cred_policy,
            "check_in_per_round": TOCSettingsService._coerce_bool(
                raw_policy.get("require_check_in_per_round", checkin_cfg.get("per_round", False)),
                default=False,
            ),
            "lobby_round_overrides": TOCSettingsService._normalize_lobby_round_overrides(
                raw_policy.get("per_round_overrides", {}),
                capabilities=capabilities,
            ),
            "lobby_capabilities": TOCSettingsService._serialize_lobby_capabilities(capabilities),
        }

    # ------------------------------------------------------------------
    # Registration Form Configuration
    # ------------------------------------------------------------------

    @staticmethod
    def get_form_configuration(tournament: Tournament) -> dict:
        cfg = TournamentFormConfiguration.get_or_create_for_tournament(tournament)
        game_context = TOCSettingsService._get_form_config_game_context(tournament)
        return {
            "id": cfg.id,
            "form_type": cfg.form_type,
            "enable_age_field": cfg.enable_age_field,
            "enable_country_field": cfg.enable_country_field,
            "enable_platform_field": cfg.enable_platform_field,
            "enable_rank_field": cfg.enable_rank_field,
            "enable_phone_field": cfg.enable_phone_field,
            "enable_discord_field": cfg.enable_discord_field,
            "enable_preferred_contact_field": cfg.enable_preferred_contact_field,
            "enable_team_logo_upload": cfg.enable_team_logo_upload,
            "enable_team_banner_upload": cfg.enable_team_banner_upload,
            "enable_team_bio": cfg.enable_team_bio,
            "enable_captain_whatsapp_field": cfg.enable_captain_whatsapp_field,
            "enable_captain_phone_field": cfg.enable_captain_phone_field,
            "enable_captain_discord_field": cfg.enable_captain_discord_field,
            "enable_payment_mobile_number_field": cfg.enable_payment_mobile_number_field,
            "enable_payment_screenshot_field": cfg.enable_payment_screenshot_field,
            "enable_payment_notes_field": cfg.enable_payment_notes_field,
            "enable_preferred_communication": cfg.enable_preferred_communication,
            "communication_channels": cfg.get_communication_channels(),
            "game_context": game_context,
            "player_fields": TOCSettingsService._player_fields(tournament),
            "fields_locked": passport_policy.policy_locked(tournament),
            "passport_required": passport_policy.passport_required(tournament),
            "solo": tournament.participation_type == Tournament.SOLO,
            "has_entry_fee": bool(tournament.has_entry_fee),
            "quick_join": quick_join_service.quick_mode(tournament),
            "smart_recommendations": TOCSettingsService._build_form_config_recommendations(
                tournament,
                game_context,
            ),
            "updated_at": cfg.updated_at.isoformat() if getattr(cfg, "updated_at", None) else None,
        }

    @staticmethod
    def _player_fields(tournament: Tournament) -> list[dict]:
        """The game detail fields a solo entrant can be asked for, with this event's setting for each."""
        game = tournament.game
        if tournament.participation_type != Tournament.SOLO or not game:
            return []
        decided = quick_join_service.fixed_values(tournament)  # e.g. platform, which the event already sets
        rows = [
            {"name": cfg.field_name, "label": cfg.display_name, "fixed": bool(cfg.is_required),
             "state": quick_join_service.field_state(cfg, game, tournament)}
            for cfg in game.identity_configs.order_by("order", "id") if cfg.field_name not in decided
        ]
        rows.append({"name": quick_join_service.MESSENGER, "label": "Messenger name", "fixed": False,
                     "state": quick_join_service.messenger_state(tournament)})
        return rows

    @staticmethod
    def _get_form_config_game_context(tournament: Tournament) -> dict:
        game = getattr(tournament, "game", None)
        if not game:
            return {}

        identity_fields = []
        try:
            identity_fields = list(
                game.identity_configs.order_by("order", "id").values(
                    "field_name",
                    "display_name",
                    "is_required",
                    "placeholder",
                    "help_text",
                )
            )
        except Exception:
            logger.exception("Failed to load game identity config for tournament=%s", tournament.id)

        return {
            "name": game.name,
            "display_name": game.display_name,
            "slug": game.slug,
            "category": game.category,
            "category_label": TOCSettingsService.CATEGORY_LABELS.get(game.category, game.category),
            "game_type": game.game_type,
            "game_type_label": TOCSettingsService.GAME_TYPE_LABELS.get(game.game_type, game.game_type),
            "platforms": game.platforms or [],
            "has_servers": bool(game.has_servers),
            "has_rank_system": bool(game.has_rank_system),
            "available_rank_count": len(game.available_ranks or []),
            "is_passport_supported": bool(getattr(game, "is_passport_supported", False)),
            "game_id_label": getattr(game, "game_id_label", "") or "Game ID",
            "game_id_placeholder": getattr(game, "game_id_placeholder", "") or "Enter your in-game identifier",
            "identity_fields": identity_fields,
        }

    @staticmethod
    def _build_form_config_recommendations(tournament: Tournament, game_context: dict) -> list[dict[str, Any]]:
        recommendations: list[dict[str, Any]] = []
        platforms = game_context.get("platforms") or []

        if game_context.get("game_type") in {"TEAM_VS_TEAM", "BATTLE_ROYALE"}:
            recommendations.append(
                {
                    "id": "team_competitive",
                    "title": "Team Competitive Blueprint",
                    "summary": "Prepare structured team intake with coordinator reliability.",
                    "reason": "Your game format often requires captain communication and team assets.",
                    "changes": {
                        "form_type": "default_team",
                        "enable_team_logo_upload": True,
                        "enable_team_bio": True,
                        "enable_captain_whatsapp_field": True,
                        "enable_captain_phone_field": True,
                        "enable_captain_discord_field": True,
                        "enable_preferred_communication": True,
                    },
                    "channels": [
                        {"key": "discord", "label": "Discord", "placeholder": "discord.gg/yourserver", "required": True},
                        {"key": "whatsapp", "label": "WhatsApp", "placeholder": "+8801XXXXXXXXX", "required": False},
                    ],
                }
            )

        if game_context.get("has_rank_system"):
            recommendations.append(
                {
                    "id": "ranked_verification",
                    "title": "Ranked Validation Layer",
                    "summary": "Collect rank signal for seeding and fair matchmaking.",
                    "reason": "This game has a rank ecosystem. Rank data improves bracket quality.",
                    "changes": {
                        "enable_rank_field": True,
                        "enable_platform_field": True,
                        "enable_country_field": True,
                    },
                    "channels": [],
                }
            )

        if game_context.get("has_servers") or len(platforms) > 1:
            recommendations.append(
                {
                    "id": "region_readiness",
                    "title": "Server & Region Readiness",
                    "summary": "Capture platform/server context to reduce scheduling friction.",
                    "reason": "Multi-platform or server-sensitive games need region-aware enrollment.",
                    "changes": {
                        "enable_platform_field": True,
                        "enable_country_field": True,
                        "enable_preferred_contact_field": True,
                    },
                    "channels": [
                        {"key": "telegram", "label": "Telegram", "placeholder": "@team_handle", "required": False},
                    ],
                }
            )

        if bool(getattr(tournament, "has_entry_fee", False)):
            recommendations.append(
                {
                    "id": "payment_proof_strict",
                    "title": "Payment Verification Safety",
                    "summary": "Add mandatory payment evidence to reduce manual disputes.",
                    "reason": "Entry-fee tournaments benefit from structured proof fields.",
                    "changes": {
                        "enable_payment_mobile_number_field": True,
                        "enable_payment_screenshot_field": True,
                        "enable_payment_notes_field": True,
                    },
                    "channels": [],
                }
            )

        if game_context.get("is_passport_supported"):
            recommendations.append(
                {
                    "id": "passport_ready",
                    "title": "Passport-Ready Identity",
                    "summary": "Guide players toward immutable contact and identity signals.",
                    "reason": "Game Passport support benefits from consistent player verification metadata.",
                    "changes": {
                        "enable_discord_field": True,
                        "enable_phone_field": True,
                        "enable_preferred_contact_field": True,
                    },
                    "channels": [
                        {"key": "email", "label": "Email", "placeholder": "name@example.com", "required": True},
                    ],
                }
            )

        return recommendations[:5]

    @staticmethod
    def update_form_configuration(tournament: Tournament, data: dict) -> dict:
        cfg = TournamentFormConfiguration.get_or_create_for_tournament(tournament)

        incoming = data.get("identity_field_states")
        chosen = None
        if incoming is not None:
            if not isinstance(incoming, dict):
                return {"error": "identity_field_states must be an object."}
            rows = {row["name"]: row for row in TOCSettingsService._player_fields(tournament)}
            changes = {}
            for name, state in incoming.items():
                row = rows.get(name)
                if not row or state not in quick_join_service.STATES:
                    return {"error": f"Unknown field setting: {name}."}
                if row["fixed"] and state != "required":
                    return {"error": f"{row['label']} is required by the game and cannot be changed."}
                if state != row["state"]:
                    changes[name] = state
            if changes:
                if passport_policy.policy_locked(tournament):
                    return {"error": "Player details are locked once registration opens or anyone has registered."}
                config = tournament.config if isinstance(tournament.config, dict) else {}
                chosen = {**config, quick_join_service.STATES_KEY:
                          {**(config.get(quick_join_service.STATES_KEY) or {}), **changes}}

        bool_fields = {
            "enable_age_field",
            "enable_country_field",
            "enable_platform_field",
            "enable_rank_field",
            "enable_phone_field",
            "enable_discord_field",
            "enable_preferred_contact_field",
            "enable_team_logo_upload",
            "enable_team_banner_upload",
            "enable_team_bio",
            "enable_captain_whatsapp_field",
            "enable_captain_phone_field",
            "enable_captain_discord_field",
            "enable_payment_mobile_number_field",
            "enable_payment_screenshot_field",
            "enable_payment_notes_field",
            "enable_preferred_communication",
        }
        changed = []

        for field in bool_fields:
            if field in data and hasattr(cfg, field):
                setattr(
                    cfg,
                    field,
                    TOCSettingsService._coerce_bool(
                        data.get(field),
                        default=bool(getattr(cfg, field, False)),
                    ),
                )
                changed.append(field)

        if "form_type" in data:
            form_type = str(data.get("form_type") or "").strip()
            valid_form_types = {choice[0] for choice in TournamentFormConfiguration.FORM_TYPE_CHOICES}
            if form_type and form_type in valid_form_types:
                cfg.form_type = form_type
                changed.append("form_type")

        if "communication_channels" in data:
            raw_channels = data.get("communication_channels")
            if not isinstance(raw_channels, list):
                return {"error": "communication_channels must be an array."}

            normalized_channels = []
            seen_keys = set()
            for item in raw_channels:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("key") or "").strip().lower().replace(" ", "_")
                label = str(item.get("label") or "").strip()
                if not key or not label:
                    continue
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                normalized_channels.append({
                    "key": key,
                    "label": label,
                    "placeholder": str(item.get("placeholder") or label).strip(),
                    "icon": str(item.get("icon") or "circle").strip(),
                    "required": TOCSettingsService._coerce_bool(item.get("required"), default=False),
                    "type": str(item.get("type") or "text").strip() or "text",
                })

            cfg.communication_channels = normalized_channels
            changed.append("communication_channels")

        if changed:
            cfg.save(update_fields=sorted(set(changed + ["updated_at"])))
        if chosen is not None:
            tournament.config = chosen
            tournament.save(update_fields=["config", "updated_at"])
            changed.append("identity_field_states")

        return {
            "updated_fields": sorted(set(changed)),
            "configuration": TOCSettingsService.get_form_configuration(tournament),
        }

    # ------------------------------------------------------------------
    # Tournament Settings (basic info)
    # ------------------------------------------------------------------

    @staticmethod
    def _apply_official_social_defaults(tournament: Tournament, social: dict[str, Any]) -> dict[str, Any]:
        if not getattr(tournament, "is_official", False):
            return social

        merged = dict(social)
        for key, default_value in TOCSettingsService.OFFICIAL_SOCIAL_DEFAULTS.items():
            existing = merged.get(key)
            if existing is None or str(existing).strip() == "":
                merged[key] = default_value
        return merged

    @staticmethod
    def _matches_exist(tournament: Tournament) -> bool:
        return (
            Match.objects.filter(tournament=tournament, is_deleted=False).exists()
            or Bracket.objects.filter(tournament=tournament).exists()
        )

    @staticmethod
    def _sign_ups_exist(tournament: Tournament) -> bool:
        return Registration.objects.filter(tournament=tournament, is_deleted=False).exclude(
            status__in=[Registration.REJECTED, Registration.CANCELLED, Registration.DRAFT],
        ).exists()

    @staticmethod
    def _get_play_settings(tournament: Tournament) -> dict:
        stage = GroupStage.objects.filter(tournament=tournament).order_by("-created_at").first()
        points = GroupStageService.points_system(tournament, stage.config if stage else None)
        config = GameMatchConfig.objects.filter(tournament=tournament).first()
        return {
            "default_match_format": config.default_match_format if config else "bo1",
            **{f"points_{outcome}": points[outcome] for outcome in ("win", "draw", "loss")},
        }

    @staticmethod
    def get_settings(tournament: Tournament) -> dict:
        """Return editable tournament fields grouped by section (1:1 model parity)."""
        t = tournament
        event_zone = _event_timezone(t.timezone_name)
        lobby_policy = TOCSettingsService._get_lobby_policy_config(t)
        social_settings = TOCSettingsService._apply_official_social_defaults(
            t,
            {
                "contact_email": getattr(t, "contact_email", ""),
                "contact_phone": getattr(t, "contact_phone", ""),
                "social_discord": getattr(t, "social_discord", ""),
                "discord_webhook_url": getattr(t, "discord_webhook_url", ""),
                "social_twitter": getattr(t, "social_twitter", ""),
                "social_instagram": getattr(t, "social_instagram", ""),
                "social_youtube": getattr(t, "social_youtube", ""),
                "social_website": getattr(t, "social_website", ""),
                "social_facebook": getattr(t, "social_facebook", ""),
                "social_tiktok": getattr(t, "social_tiktok", ""),
                "support_info": getattr(t, "support_info", ""),
            },
        )
        return {
            "_meta": {
                "settings_version": t.updated_at.isoformat() if getattr(t, "updated_at", None) else None,
            },
            "rich_text_html": {
                field: render_rich_text(
                    public_description(t.description) if field == "description" else getattr(t, field, "")
                )
                for field in RICH_TEXT_FIELDS
            },
            "basic": {
                "name": t.name,
                "slug": t.slug,
                "description": t.description or "",
                "status": t.status,
                "is_official": getattr(t, "is_official", False),
                "is_featured": getattr(t, "is_featured", False),
            },
            "media": {
                "banner_image": t.banner_image.url if getattr(t, "banner_image", None) and t.banner_image else "",
                "thumbnail_image": t.thumbnail_image.url if getattr(t, "thumbnail_image", None) and t.thumbnail_image else "",
                "promo_video_url": getattr(t, "promo_video_url", "") or "",
                "stream_twitch_url": getattr(t, "stream_twitch_url", "") or "",
                "stream_youtube_url": getattr(t, "stream_youtube_url", "") or "",
            },
            "format": {
                "format": t.format,
                "participation_type": getattr(t, "participation_type", ""),
                "platform": getattr(t, "platform", ""),
                "mode": getattr(t, "mode", "online"),
                "max_participants": t.max_participants,
                "min_participants": getattr(t, "min_participants", 0),
                "max_guest_teams": getattr(t, "max_guest_teams", 0),
                "allow_display_name_override": getattr(t, "allow_display_name_override", False),
                "require_game_passport": passport_policy.passport_required(t),
                "passport_optional_supported": passport_policy.optional_supported(t),
                "passport_policy_locked": passport_policy.policy_locked(t),
                "format_locked": TOCSettingsService._matches_exist(t),
                "participation_locked": TOCSettingsService._sign_ups_exist(t),
            },
            "play": TOCSettingsService._get_play_settings(t),
            "dates": {
                "registration_start": (
                    t.registration_start.astimezone(event_zone).isoformat() if t.registration_start else None
                ),
                "registration_end": (
                    t.registration_end.astimezone(event_zone).isoformat() if t.registration_end else None
                ),
                "tournament_start": (
                    t.tournament_start.astimezone(event_zone).isoformat() if t.tournament_start else None
                ),
                "tournament_end": (
                    t.tournament_end.astimezone(event_zone).isoformat() if t.tournament_end else None
                ),
                "timezone_name": getattr(t, "timezone_name", "Asia/Dhaka") or "Asia/Dhaka",
            },
            "venue": {
                "venue_name": getattr(t, "venue_name", "") or "",
                "venue_city": getattr(t, "venue_city", "") or "",
                "venue_address": getattr(t, "venue_address", "") or "",
                "venue_map_url": getattr(t, "venue_map_url", "") or "",
            },
            "fees": {
                "has_entry_fee": getattr(t, "has_entry_fee", False),
                "entry_fee_amount": str(getattr(t, "entry_fee_amount", 0)),
                "entry_fee_currency": getattr(t, "entry_fee_currency", "BDT"),
                "entry_fee_deltacoin": str(getattr(t, "entry_fee_deltacoin", 0)),
                "payment_deadline_hours": getattr(t, "payment_deadline_hours", 24),
                "refund_policy": getattr(t, "refund_policy", ""),
                "refund_policy_text": getattr(t, "refund_policy_text", "") or "",
                "enable_fee_waiver": getattr(t, "enable_fee_waiver", False),
                "fee_waiver_top_n_teams": getattr(t, "fee_waiver_top_n_teams", 0),
            },
            "prizes": {
                "prize_pool": str(t.prize_pool) if t.prize_pool else "0",
                "prize_currency": getattr(t, "prize_currency", "USD"),
                "prize_deltacoin": str(getattr(t, "prize_deltacoin", 0)),
                "prize_distribution": getattr(t, "prize_distribution", {}),
            },
            "rules": {
                "rules_text": getattr(t, "rules_text", "") or "",
                "terms_and_conditions": getattr(t, "terms_and_conditions", "") or "",
                "require_terms_acceptance": getattr(t, "require_terms_acceptance", False),
                "rules_pdf": t.rules_pdf.url if getattr(t, "rules_pdf", None) and t.rules_pdf else "",
                "terms_pdf": t.terms_pdf.url if getattr(t, "terms_pdf", None) and t.terms_pdf else "",
            },
            "features": {
                "enable_check_in": getattr(t, "enable_check_in", False),
                "require_check_in": lobby_policy["require_check_in"],
                "require_coin_toss": lobby_policy["require_coin_toss"],
                "require_map_veto": lobby_policy["require_map_veto"],
                "require_match_evidence": lobby_policy["require_match_evidence"],
                "credential_policy": lobby_policy.get("credential_policy", "host"),
                "check_in_per_round": lobby_policy["check_in_per_round"],
                "lobby_round_overrides": lobby_policy["lobby_round_overrides"],
                "lobby_capabilities": lobby_policy["lobby_capabilities"],
                "check_in_minutes_before": getattr(t, "check_in_minutes_before", 30),
                "check_in_closes_minutes_before": getattr(t, "check_in_closes_minutes_before", 0),
                "enable_dynamic_seeding": getattr(t, "enable_dynamic_seeding", False),
                "enable_live_updates": getattr(t, "enable_live_updates", False),
                "enable_certificates": getattr(t, "enable_certificates", False),
                "enable_challenges": getattr(t, "enable_challenges", False),
                "enable_fan_voting": getattr(t, "enable_fan_voting", False),
            },
            "social": social_settings,
            "waitlist": {
                "auto_forfeit_no_shows": getattr(t, "auto_forfeit_no_shows", False),
                "waitlist_auto_promote": getattr(t, "waitlist_auto_promote", False),
                "enable_no_show_timer": getattr(t, "enable_no_show_timer", False),
                "no_show_timeout_minutes": getattr(t, "no_show_timeout_minutes", 5),
                "max_waitlist_size": getattr(t, "max_waitlist_size", 0),
            },
            "seo": {
                "meta_description": getattr(t, "meta_description", "") or "",
                "meta_keywords": getattr(t, "meta_keywords", []) or [],
            },
        }

    @staticmethod
    def _settings_error(fields: dict, sections: dict) -> dict:
        return {
            "error": {
                "type": "validation",
                "code": "settings_validation_failed",
                "message": "Please fix the highlighted settings fields and try again.",
                "fields": fields,
                "sections": sections,
            }
        }

    @staticmethod
    def update_settings(tournament: Tournament, data: dict, expected_settings_version: str | None = None) -> dict:
        """Flat-merge provided fields into the Tournament model with structured validation."""
        if not isinstance(data, dict):
            data = {}

        data = dict(data)
        incoming_is_official = data.get("is_official", getattr(tournament, "is_official", False))
        if incoming_is_official:
            for key, default_value in TOCSettingsService.OFFICIAL_SOCIAL_DEFAULTS.items():
                value = data.get(key)
                if value is None or str(value).strip() == "":
                    data[key] = default_value

        updatable = {
            # Basic
            "name", "description", "status", "is_official", "is_featured",
            # Format
            "format", "participation_type", "platform", "mode",
            "max_participants", "min_participants",
            "max_guest_teams", "allow_display_name_override",
            # Dates
            "registration_start", "registration_end",
            "tournament_start", "tournament_end",
            "timezone_name",
            # Venue
            "venue_name", "venue_city", "venue_address", "venue_map_url",
            # Fees
            "has_entry_fee", "entry_fee_amount", "entry_fee_currency",
            "entry_fee_deltacoin", "payment_deadline_hours",
            "refund_policy", "refund_policy_text",
            "enable_fee_waiver", "fee_waiver_top_n_teams",
            # Prizes
            "prize_pool", "prize_currency", "prize_deltacoin", "prize_distribution",
            # Rules
            "rules_text", "terms_and_conditions", "require_terms_acceptance",
            # Features
            "enable_check_in", "check_in_minutes_before", "check_in_closes_minutes_before",
            "enable_dynamic_seeding", "enable_live_updates", "enable_certificates",
            "enable_challenges", "enable_fan_voting",
            # Media (text URLs only; file uploads via separate endpoint)
            "promo_video_url", "stream_twitch_url", "stream_youtube_url",
            # Social & Contact
            "contact_email", "contact_phone",
            "social_discord", "discord_webhook_url", "social_twitter",
            "social_instagram", "social_youtube", "social_website",
            "social_facebook", "social_tiktok", "support_info",
            # Waitlist
            "auto_forfeit_no_shows", "waitlist_auto_promote",
            "enable_no_show_timer", "no_show_timeout_minutes", "max_waitlist_size",
            # SEO
            "meta_description", "meta_keywords",
        }

        if expected_settings_version is not None:
            parsed_expected = parse_datetime(str(expected_settings_version)) if expected_settings_version else None
            if parsed_expected is None:
                return {
                    "error": {
                        "type": "validation",
                        "code": "settings_validation_failed",
                        "message": "Please fix the highlighted settings fields and try again.",
                        "fields": {
                            "settings_version": ["Settings version is invalid. Refresh and try again."],
                        },
                        "sections": {},
                    }
                }

            current_version = getattr(tournament, "updated_at", None)
            if current_version:
                delta_seconds = abs((current_version - parsed_expected).total_seconds())
                # 300-second window: allows for Celery background tasks (~5-min cadence)
                # that touch tournament.updated_at without the user's knowledge.
                # True concurrent-edit conflicts (two humans editing simultaneously)
                # are caught at > 5 minutes apart, which is still meaningful protection.
                if delta_seconds > 300:
                    return {
                        "error": {
                            "type": "conflict",
                            "code": "settings_version_conflict",
                            "message": "Settings changed elsewhere. Refresh and apply your changes again.",
                            "server_settings_version": current_version.isoformat(),
                        }
                    }

        # Handle image clear requests (clear_banner_image / clear_thumbnail_image = true)
        _IMAGE_CLEAR_MAP = {
            "clear_banner_image": "banner_image",
            "clear_thumbnail_image": "thumbnail_image",
        }
        _image_clears = []
        for clear_key, field_name in _IMAGE_CLEAR_MAP.items():
            if data.get(clear_key):
                _image_clears.append(field_name)
                data.pop(clear_key, None)

        # Browser datetime-local values are wall times in the event's named zone.
        # Explicit offsets from API clients already identify an instant; retain them.
        event_zone = _event_timezone(data.get("timezone_name") or tournament.timezone_name)
        date_fields = ("registration_start", "registration_end", "tournament_start", "tournament_end")
        for field in date_fields:
            if data.get(field) == "":
                data[field] = None
            parsed = _parse_settings_datetime(data.get(field))
            if parsed is not None:
                data[field] = timezone.make_aware(parsed, event_zone) if timezone.is_naive(parsed) else parsed

        lobby_capabilities = TOCSettingsService._lobby_capabilities_for_tournament(tournament)

        field_errors, section_errors = TOCSettingsService._validate_settings_payload(
            data,
            lobby_capabilities=lobby_capabilities,
            existing_dates={field: getattr(tournament, field) for field in date_fields},
            existing={field: getattr(tournament, field, None) for field in ("entry_fee_amount", "no_show_timeout_minutes")},
        )
        if data.get("format", tournament.format) != tournament.format and TOCSettingsService._matches_exist(tournament):
            field_errors["format"] = ["The matches are already made. Start the bracket again to change the format."]
        if (
            data.get("participation_type", tournament.participation_type) != tournament.participation_type
            and TOCSettingsService._sign_ups_exist(tournament)
        ):
            field_errors["participation_type"] = ["Sign-ups already came in, so this cannot change."]
        points = {}
        for outcome in ("win", "draw", "loss"):
            if (key := f"points_{outcome}") in data:
                try:
                    points[outcome] = int(data[key])
                except (TypeError, ValueError):
                    field_errors[key] = ["Enter a whole number."]
        if points and not any(key.startswith("points_") for key in field_errors):
            points = {**GroupStageService.points_system(tournament), **points}
            if not 100 >= points["win"] > points["loss"] >= -100 or not points["win"] >= points["draw"] >= points["loss"]:
                field_errors[f"points_{next(key for key in ('win', 'draw', 'loss') if f'points_{key}' in data)}"] = [
                    "A win must give the most points and a loss the fewest."]
        if data.get("default_match_format", "bo1") not in ("bo1", "bo3", "bo5", "bo7"):
            field_errors["default_match_format"] = ["Choose one of the lengths in the list."]
        if field_errors or section_errors:
            return TOCSettingsService._settings_error(field_errors, section_errors)

        config = tournament.config if isinstance(tournament.config, dict) else {}
        config = dict(config)
        checkin_cfg = config.get("checkin") if isinstance(config.get("checkin"), dict) else {}
        lobby_policy = config.get(TOCSettingsService.LOBBY_POLICY_CONFIG_KEY)
        if not isinstance(lobby_policy, dict):
            lobby_policy = {}

        config_changed = False
        entry_policy_changed = False

        # Backward/forward compatible aliases for check-in requirement.
        if "require_check_in" in data and "enable_check_in" not in data:
            data["enable_check_in"] = TOCSettingsService._coerce_bool(data.get("require_check_in"), default=False)
        elif "enable_check_in" in data and "require_check_in" not in data:
            data["require_check_in"] = TOCSettingsService._coerce_bool(data.get("enable_check_in"), default=False)

        if points:
            config["points_system"] = points
            tournament.config = config
            config_changed = True

        if "require_game_passport" in data:
            required = TOCSettingsService._coerce_bool(data.get("require_game_passport"), default=True)
            if required != passport_policy.passport_required(tournament):
                problem = ""
                if passport_policy.policy_locked(tournament):
                    problem = "Entry rules are fixed once registration has opened."
                elif not required and not passport_policy.optional_supported(tournament):
                    problem = "Only solo events can make the Game Passport optional."
                if problem:
                    return {"error": {"type": "validation", "code": "settings_validation_failed", "message": problem,
                                      "fields": {"require_game_passport": [problem]}, "sections": {}}}
                config[passport_policy.KEY] = required
                tournament.config = config
                entry_policy_changed = True

        if "require_check_in" in data:
            lobby_policy["require_check_in"] = TOCSettingsService._coerce_bool(data.get("require_check_in"), default=False)
            config_changed = True

        if "require_coin_toss" in data:
            lobby_policy["require_coin_toss"] = TOCSettingsService._coerce_bool(
                data.get("require_coin_toss"),
                default=bool(lobby_capabilities.get("default_require_coin_toss", True)),
            )
            config_changed = True

        if "require_map_veto" in data:
            lobby_policy["require_map_veto"] = TOCSettingsService._coerce_bool(
                data.get("require_map_veto"),
                default=bool(lobby_capabilities.get("default_require_map_veto", True)),
            )
            config_changed = True

        if "require_match_evidence" in data:
            lobby_policy["require_match_evidence"] = TOCSettingsService._coerce_bool(
                data.get("require_match_evidence"),
                default=False,
            )
            config_changed = True

        if "credential_policy" in data:
            raw_cp = str(data.get("credential_policy") or "host").strip().lower()
            if raw_cp not in {"host", "organizer", "staff"}:
                raw_cp = "host"
            lobby_policy["credential_policy"] = raw_cp
            config_changed = True

        if "check_in_per_round" in data:
            per_round = TOCSettingsService._coerce_bool(data.get("check_in_per_round"), default=False)
            lobby_policy["require_check_in_per_round"] = per_round
            checkin_cfg["per_round"] = per_round
            config["checkin"] = checkin_cfg
            config_changed = True

        if "lobby_round_overrides" in data:
            lobby_policy["per_round_overrides"] = TOCSettingsService._normalize_lobby_round_overrides(
                data.get("lobby_round_overrides"),
                capabilities=lobby_capabilities,
            )
            config_changed = True

        if config_changed:
            defaults = {
                "require_check_in": TOCSettingsService._coerce_bool(
                    getattr(tournament, "enable_check_in", False),
                    default=False,
                ),
                "require_coin_toss": bool(lobby_capabilities.get("default_require_coin_toss", True)),
                "require_map_veto": bool(lobby_capabilities.get("default_require_map_veto", True)),
            }

            normalized_flags = apply_lobby_policy_capabilities(
                {
                    "require_check_in": TOCSettingsService._coerce_bool(
                        lobby_policy.get("require_check_in"),
                        default=defaults["require_check_in"],
                    ),
                    "require_coin_toss": TOCSettingsService._coerce_bool(
                        lobby_policy.get("require_coin_toss"),
                        default=defaults["require_coin_toss"],
                    ),
                    "require_map_veto": TOCSettingsService._coerce_bool(
                        lobby_policy.get("require_map_veto"),
                        default=defaults["require_map_veto"],
                    ),
                },
                lobby_capabilities,
            )

            lobby_policy["require_check_in"] = normalized_flags["require_check_in"]
            lobby_policy["require_coin_toss"] = normalized_flags["require_coin_toss"]
            lobby_policy["require_map_veto"] = normalized_flags["require_map_veto"]
            lobby_policy["per_round_overrides"] = TOCSettingsService._normalize_lobby_round_overrides(
                lobby_policy.get("per_round_overrides", {}),
                capabilities=lobby_capabilities,
            )

            config[TOCSettingsService.LOBBY_POLICY_CONFIG_KEY] = lobby_policy
            tournament.config = config

        # RP — lifecycle-aware status transition guard.
        # The settings PUT previously blind-``setattr``'d any incoming
        # ``status`` value, bypassing the formal state machine. An admin
        # trying to flip a Completed tournament back to Live caused a 500
        # downstream because the resulting state was illegal for various
        # post-save listeners.
        # Now: if status is changing, validate against the lifecycle graph
        # and return a friendly 400 explaining why. Bypass auto-advance
        # noise by checking only the explicit user-requested transition.
        if "status" in data:
            requested_status = str(data.get("status") or "").strip().lower()
            current_status = str(getattr(tournament, "status", "") or "").strip().lower()
            if requested_status and requested_status != current_status:
                from apps.tournaments.services.lifecycle_service import (
                    TournamentLifecycleService,
                )
                allowed = False
                next_states: list[str] = []
                rejection_reason = ""
                try:
                    next_states = sorted(
                        TournamentLifecycleService.allowed_transitions(tournament)
                    )
                    can_go, why = TournamentLifecycleService.can_transition(
                        tournament, requested_status,
                    )
                    allowed = bool(can_go)
                    rejection_reason = (why or "") if not allowed else ""
                except Exception:
                    # Fall back to permissive — better to attempt save than
                    # to block on a service-import failure. The original
                    # save-time exception path will still surface if the
                    # transition is illegal at DB level.
                    allowed = True
                if not allowed:
                    suggestion_parts = []
                    if current_status == "completed":
                        suggestion_parts.append(
                            "Completed tournaments can only be archived. "
                            "Use the Clone Tournament action in Settings → "
                            "Danger Zone to create a fresh event with the "
                            "same configuration."
                        )
                    elif current_status in {"cancelled", "archived"}:
                        suggestion_parts.append(
                            f"{current_status.capitalize()} tournaments cannot be re-opened. "
                            "Clone this tournament to create a new event."
                        )
                    elif requested_status in next_states and rejection_reason:  # allowed step, not yet
                        suggestion_parts.append(rejection_reason + ".")
                    elif next_states:
                        suggestion_parts.append(
                            "Valid next states: " + ", ".join(sorted(next_states)) + "."
                        )
                    suggestion = " ".join(suggestion_parts) if suggestion_parts else ""
                    return {
                        "error": {
                            "type": "validation",
                            "code": "invalid_lifecycle_transition",
                            "message": (
                                f"Cannot change tournament status from "
                                f"'{current_status}' to '{requested_status}'. "
                                + suggestion
                            ).strip(),
                            "fields": {
                                "status": [
                                    f"Direct transition from {current_status} "
                                    f"to {requested_status} is not allowed."
                                ],
                            },
                            "sections": {
                                "settings-basic": [
                                    "Tournament lifecycle transition rejected."
                                ],
                            },
                            "current_status": current_status,
                            "requested_status": requested_status,
                            "allowed_next_states": next_states,
                        }
                    }

        changed: list[str] = []
        for key, value in data.items():
            if key in updatable and hasattr(tournament, key):
                if key in RICH_TEXT_FIELDS:
                    value = clean_rich_text_source(value)
                setattr(tournament, key, value)
                changed.append(key)

        # The model's own rules catch what the checks above do not: choices, lengths and number types.
        try:
            tournament.clean_fields(exclude={field.name for field in tournament._meta.fields} - set(changed))
        except DjangoValidationError as exc:
            tournament.refresh_from_db()
            return TOCSettingsService._settings_error(exc.message_dict, {})

        if config_changed or entry_policy_changed:
            changed.append("config")

        # Apply image clears (from clear_banner_image / clear_thumbnail_image flags)
        for img_field in _image_clears:
            try:
                file_obj = getattr(tournament, img_field, None)
                if file_obj and file_obj.name:
                    file_obj.delete(save=False)
                setattr(tournament, img_field, None)
                changed.append(img_field)
            except Exception:
                pass

        if changed:
            unique_fields = sorted(set(changed))
            tournament.save(
                update_fields=unique_fields + ["updated_at"] if hasattr(tournament, "updated_at") else unique_fields
            )

        if "default_match_format" in data:
            GameMatchConfig.objects.update_or_create(
                tournament=tournament, defaults={"default_match_format": data["default_match_format"]},
            )
        if points:
            for stage_id in GroupStage.objects.filter(tournament=tournament).values_list("id", flat=True):
                GroupStageService.calculate_group_standings(stage_id, include_scored_data=False)

        # If a date that affects the lifecycle pipeline changed, clear any stuck
        # cooldown cache keys so the next cron cycle re-evaluates immediately.
        date_fields_changed = {'registration_start', 'registration_end', 'tournament_start', 'tournament_end'}
        if set(changed) & date_fields_changed:
            try:
                from django.core.cache import cache as _cache
                for _key_suffix in ('reg_closed', 'reg_reopen', 'live'):
                    _cache.delete(f'lifecycle:advance_skip:{tournament.id}:{_key_suffix}')
                # Kick off an immediate auto-advance evaluation so the status
                # updates within seconds rather than waiting for the next cron tick.
                from apps.tournaments.services.lifecycle_service import TournamentLifecycleService
                TournamentLifecycleService.auto_advance(tournament)
            except Exception:
                pass  # Non-fatal — next cron tick will pick it up.

        # A newly published event can open registration at once; report the real status so the form never resends a stale one.
        if "status" in changed:
            try:
                from apps.tournaments.services.lifecycle_service import TournamentLifecycleService
                TournamentLifecycleService.auto_advance(tournament)
                tournament.refresh_from_db(fields=["status", "updated_at"])
            except Exception:
                logger.warning("auto_advance after settings save failed", exc_info=True)

        current_version = getattr(tournament, "updated_at", None)
        return {
            "status": tournament.status,
            "updated_fields": sorted(set(changed)),
            "settings_version": current_version.isoformat() if current_version else None,
        }

    @staticmethod
    def _validate_settings_payload(
        data: dict,
        *,
        lobby_capabilities: dict[str, Any] | None = None,
        existing_dates: dict[str, Any] | None = None,
        existing: dict[str, Any] | None = None,
    ) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
        field_errors: dict[str, list[str]] = {}
        section_errors: dict[str, list[str]] = {}

        def add_field_error(field: str, message: str) -> None:
            field_errors.setdefault(field, []).append(message)

        def add_section_error(section: str, message: str) -> None:
            section_errors.setdefault(section, []).append(message)

        def _as_int(value: Any) -> int | None:
            if value is None or value == "":
                return None
            try:
                return int(value)
            except (TypeError, ValueError):
                return None

        def _as_float(value: Any) -> float | None:
            if value is None or value == "":
                return None
            try:
                return float(value)
            except (TypeError, ValueError):
                return None

        name = data.get("name")
        if name is not None:
            if not str(name).strip():
                add_field_error("name", "Tournament name is required.")
            elif len(str(name).strip()) > 255:
                add_field_error("name", "Tournament name must be 255 characters or fewer.")

        max_participants = _as_int(data.get("max_participants"))
        min_participants = _as_int(data.get("min_participants"))
        if "max_participants" in data:
            if max_participants is None:
                add_field_error("max_participants", "Max participants must be a number.")
            elif max_participants < 2:
                add_field_error("max_participants", "Max participants must be at least 2.")

        if "min_participants" in data:
            if min_participants is None:
                add_field_error("min_participants", "Min participants must be a number.")
            elif min_participants < 0:
                add_field_error("min_participants", "Min participants cannot be negative.")

        if max_participants is not None and min_participants is not None and min_participants > max_participants:
            add_field_error("min_participants", "Min participants cannot exceed max participants.")
            add_section_error("settings-format", "Participant limits are inconsistent.")

        max_guest_teams = _as_int(data.get("max_guest_teams"))
        if "max_guest_teams" in data:
            if max_guest_teams is None:
                add_field_error("max_guest_teams", "Max guest teams must be a number.")
            elif max_guest_teams < 0:
                add_field_error("max_guest_teams", "Max guest teams cannot be negative.")

        if data.get("contact_email"):
            try:
                validate_email(data["contact_email"])
            except DjangoValidationError:
                add_field_error("contact_email", "Enter a valid email address.")

        url_fields = (
            "promo_video_url",
            "stream_twitch_url",
            "stream_youtube_url",
            "venue_map_url",
            "social_discord",
            "discord_webhook_url",
            "social_twitter",
            "social_facebook",
            "social_tiktok",
            "social_instagram",
            "social_youtube",
            "social_website",
        )
        url_validator = URLValidator(schemes=["http", "https"])
        for field in url_fields:
            value = data.get(field)
            if not value:
                continue
            try:
                url_validator(str(value))
            except DjangoValidationError:
                add_field_error(field, "Enter a valid URL starting with http:// or https://.")

        timezone_name = data.get("timezone_name")
        if timezone_name:
            try:
                ZoneInfo(str(timezone_name))
            except (ZoneInfoNotFoundError, ValueError):
                add_field_error("timezone_name", "Select a valid timezone.")

        existing_dates = existing_dates or {}
        names = {
            "registration_start": "Registration start", "registration_end": "Registration end",
            "tournament_start": "Tournament start", "tournament_end": "Tournament end",
        }
        dates = {}
        for field, label in names.items():
            if field not in data:
                dates[field] = existing_dates.get(field)
                continue
            dates[field] = _parse_settings_datetime(data[field])
            if data[field] and dates[field] is None:
                add_field_error(field, f"{label} must be a valid datetime.")

        constraints = (
            ("registration_start", "registration_end", "Registration end cannot be before registration start."),
            ("tournament_start", "tournament_end", "Tournament end cannot be before tournament start."),
            ("registration_end", "tournament_start", "Registration should close on or before tournament start."),
        )
        for start_field, end_field, message in constraints:
            if start_field not in data and end_field not in data:
                continue
            start, end = dates[start_field], dates[end_field]
            if start and end and start > end:
                field = end_field if end_field in data else start_field
                add_field_error(field, message)
                add_section_error("settings-dates", message)

        payment_deadline_hours = _as_int(data.get("payment_deadline_hours"))
        if "payment_deadline_hours" in data:
            if payment_deadline_hours is None:
                add_field_error("payment_deadline_hours", "Payment deadline must be a number of hours.")
            elif payment_deadline_hours < 0:
                add_field_error("payment_deadline_hours", "Payment deadline cannot be negative.")

        fee_waiver_top_n = _as_int(data.get("fee_waiver_top_n_teams"))
        if "fee_waiver_top_n_teams" in data:
            if fee_waiver_top_n is None:
                add_field_error("fee_waiver_top_n_teams", "Fee waiver value must be a number.")
            elif fee_waiver_top_n < 0:
                add_field_error("fee_waiver_top_n_teams", "Fee waiver value cannot be negative.")
            elif max_participants is not None and fee_waiver_top_n > max_participants:
                add_field_error("fee_waiver_top_n_teams", "Fee waiver teams cannot exceed max participants.")

        existing = existing or {}
        entry_fee_amount = _as_float(data.get("entry_fee_amount", existing.get("entry_fee_amount")))
        if data.get("has_entry_fee") is True:
            if entry_fee_amount is None:
                add_field_error("entry_fee_amount", "Entry fee amount is required when entry fee is enabled.")
            elif entry_fee_amount < 0:
                add_field_error("entry_fee_amount", "Entry fee amount cannot be negative.")

        no_show_timeout_minutes = _as_int(data.get("no_show_timeout_minutes", existing.get("no_show_timeout_minutes")))
        max_waitlist_size = _as_int(data.get("max_waitlist_size"))
        if "no_show_timeout_minutes" in data and no_show_timeout_minutes is None:
            add_field_error("no_show_timeout_minutes", "No-show timeout must be a number.")
        if "max_waitlist_size" in data:
            if max_waitlist_size is None:
                add_field_error("max_waitlist_size", "Max waitlist size must be a number.")
            elif max_waitlist_size < 0:
                add_field_error("max_waitlist_size", "Max waitlist size cannot be negative.")

        if data.get("enable_no_show_timer") is True:
            if no_show_timeout_minutes is None or no_show_timeout_minutes < 1:
                add_field_error("no_show_timeout_minutes", "No-show timeout must be at least 1 minute when timer is enabled.")
                add_section_error("settings-waitlist", "No-show timer is enabled but timeout is invalid.")

        check_in_minutes_before = _as_int(data.get("check_in_minutes_before"))
        check_in_closes_minutes_before = _as_int(data.get("check_in_closes_minutes_before"))
        if "check_in_minutes_before" in data:
            if check_in_minutes_before is None:
                add_field_error("check_in_minutes_before", "Check-in open window must be a number of minutes.")
            elif check_in_minutes_before < 0:
                add_field_error("check_in_minutes_before", "Check-in open window cannot be negative.")

        if "check_in_closes_minutes_before" in data:
            if check_in_closes_minutes_before is None:
                add_field_error("check_in_closes_minutes_before", "Check-in close offset must be a number of minutes.")
            elif check_in_closes_minutes_before < 0:
                add_field_error("check_in_closes_minutes_before", "Check-in close offset cannot be negative.")

        require_check_in = data.get("require_check_in", data.get("enable_check_in"))
        if require_check_in is True:
            if check_in_minutes_before is not None and check_in_minutes_before < 1:
                add_field_error("check_in_minutes_before", "Check-in open window must be at least 1 minute when check-in is required.")
                add_section_error("settings-features", "Check-in is required but the open window is invalid.")
            if (
                check_in_minutes_before is not None
                and check_in_closes_minutes_before is not None
                and check_in_closes_minutes_before > check_in_minutes_before
            ):
                add_field_error("check_in_closes_minutes_before", "Check-in close offset cannot exceed the open window.")
                add_section_error("settings-features", "Check-in close time exceeds the check-in open window.")

        supports_coin_toss = True
        supports_map_veto = True
        phase_mode_label = "this game"
        if isinstance(lobby_capabilities, dict):
            supports_coin_toss = bool(lobby_capabilities.get("supports_coin_toss", True))
            supports_map_veto = bool(lobby_capabilities.get("supports_map_veto", True))
            phase_mode_label = str(lobby_capabilities.get("phase_mode") or phase_mode_label)

        if (
            "require_coin_toss" in data
            and TOCSettingsService._coerce_bool(data.get("require_coin_toss"), default=False)
            and not supports_coin_toss
        ):
            add_field_error(
                "require_coin_toss",
                f"Coin toss is not supported for {phase_mode_label} lobby flow.",
            )
            add_section_error("settings-features", "Coin toss is not available for this game.")

        if (
            "require_map_veto" in data
            and TOCSettingsService._coerce_bool(data.get("require_map_veto"), default=False)
            and not supports_map_veto
        ):
            add_field_error(
                "require_map_veto",
                f"Map veto is not supported for {phase_mode_label} lobby flow.",
            )
            add_section_error("settings-features", "Map veto is not available for this game.")

        lobby_round_overrides = data.get("lobby_round_overrides")
        if lobby_round_overrides is not None:
            if not isinstance(lobby_round_overrides, dict):
                add_field_error(
                    "lobby_round_overrides",
                    "Per-round lobby overrides must be a JSON object (round -> override flags).",
                )
            else:
                for raw_round, raw_flags in lobby_round_overrides.items():
                    round_key = str(raw_round or "").strip()
                    if not round_key:
                        add_field_error("lobby_round_overrides", "Round override keys cannot be empty.")
                        continue

                    if round_key != "*":
                        try:
                            if int(round_key) < 1:
                                raise ValueError()
                        except (TypeError, ValueError):
                            add_field_error(
                                "lobby_round_overrides",
                                f'Round override key "{round_key}" must be a positive integer or "*".',
                            )
                            continue

                    if not isinstance(raw_flags, dict):
                        add_field_error(
                            "lobby_round_overrides",
                            f'Round override "{round_key}" must be an object of boolean flags.',
                        )
                        continue

                    unknown_flags = sorted(
                        set(raw_flags.keys()) - TOCSettingsService.LOBBY_POLICY_OVERRIDE_FIELDS
                    )
                    if unknown_flags:
                        add_field_error(
                            "lobby_round_overrides",
                            (
                                f'Round override "{round_key}" contains unsupported fields: '
                                f'{", ".join(unknown_flags)}.'
                            ),
                        )

                    if (
                        "require_coin_toss" in raw_flags
                        and TOCSettingsService._coerce_bool(raw_flags.get("require_coin_toss"), default=False)
                        and not supports_coin_toss
                    ):
                        add_field_error(
                            "lobby_round_overrides",
                            (
                                f'Round override "{round_key}" cannot enable coin toss '
                                f'for {phase_mode_label} lobby flow.'
                            ),
                        )

                    if (
                        "require_map_veto" in raw_flags
                        and TOCSettingsService._coerce_bool(raw_flags.get("require_map_veto"), default=False)
                        and not supports_map_veto
                    ):
                        add_field_error(
                            "lobby_round_overrides",
                            (
                                f'Round override "{round_key}" cannot enable map veto '
                                f'for {phase_mode_label} lobby flow.'
                            ),
                        )

        meta_keywords = data.get("meta_keywords")
        if meta_keywords is not None and not isinstance(meta_keywords, list):
            add_field_error("meta_keywords", "Meta keywords must be an array of strings.")

        return field_errors, section_errors

    # ------------------------------------------------------------------
    # Game Match Config
    # ------------------------------------------------------------------

    @staticmethod
    def get_game_config(tournament: Tournament) -> dict:
        try:
            cfg = tournament.game_match_config
        except GameMatchConfig.DoesNotExist:
            cfg = None

        cfg_match_settings = TOCSettingsService._safe_json_dict(getattr(cfg, "match_settings", {})) if cfg else {}
        tournament_match_settings = TOCSettingsService._safe_json_dict(getattr(tournament, "match_settings", {}))

        source_match_settings = cfg_match_settings or tournament_match_settings

        ms = TOCSettingsService._normalize_match_settings_payload(tournament, source_match_settings)

        return {
            "id": str(cfg.id) if cfg else "",
            "game_id": getattr(cfg, "game_id", None),
            "default_match_format": getattr(cfg, "default_match_format", "bo1"),
            "scoring_rules": TOCSettingsService._safe_json_dict(getattr(cfg, "scoring_rules", {})) if cfg else {},
            "match_settings": ms,
            "enable_veto": bool(getattr(cfg, "enable_veto", False)) if cfg else False,
            "veto_type": getattr(cfg, "veto_type", "standard") if cfg else "standard",
            "veto_sequence": ms.get("veto_sequence", []),
            "match_fields": [
                {"key": key, "label": label, "type": kind, "example": example}
                for key, label, kind, example in fields_for(ms["game_key"])
            ],
        }

    @staticmethod
    def save_game_config(tournament: Tournament, data: dict) -> dict:
        try:
            existing_cfg = tournament.game_match_config
        except GameMatchConfig.DoesNotExist:
            existing_cfg = None

        existing_match_settings = TOCSettingsService._safe_json_dict(
            getattr(existing_cfg, "match_settings", {}) if existing_cfg else {}
        )
        if not existing_match_settings:
            existing_match_settings = TOCSettingsService._safe_json_dict(getattr(tournament, "match_settings", {}))

        incoming_match_settings = data.get("match_settings")
        if isinstance(incoming_match_settings, dict):
            merged_match_settings = TOCSettingsService._merge_match_settings(
                existing_match_settings,
                incoming_match_settings,
            )
        else:
            merged_match_settings = dict(existing_match_settings)

        if "veto_sequence" in data:
            merged_match_settings["veto_sequence"] = data.get("veto_sequence") or []

        normalized_match_settings = TOCSettingsService._normalize_match_settings_payload(
            tournament,
            merged_match_settings,
        )

        cfg, created = GameMatchConfig.objects.update_or_create(
            tournament=tournament,
            defaults={
                "game_id": data.get("game_id", getattr(existing_cfg, "game_id", None)),
                "default_match_format": data.get(
                    "default_match_format",
                    getattr(existing_cfg, "default_match_format", "bo1"),
                ),
                "scoring_rules": data.get(
                    "scoring_rules",
                    TOCSettingsService._safe_json_dict(getattr(existing_cfg, "scoring_rules", {})),
                ),
                "match_settings": normalized_match_settings,
                "enable_veto": TOCSettingsService._coerce_bool(
                    data.get("enable_veto", getattr(existing_cfg, "enable_veto", False)),
                    default=False,
                ),
                "veto_type": data.get("veto_type", getattr(existing_cfg, "veto_type", "standard")),
            },
        )

        if TOCSettingsService._safe_json_dict(getattr(tournament, "match_settings", {})) != normalized_match_settings:
            tournament.match_settings = normalized_match_settings
            update_fields = ["match_settings"]
            if hasattr(tournament, "updated_at"):
                update_fields.append("updated_at")
            tournament.save(update_fields=update_fields)

        return {
            "id": str(cfg.id),
            "created": created,
            "match_settings": normalized_match_settings,
        }

    # ------------------------------------------------------------------
    # Map Pool
    # ------------------------------------------------------------------

    @staticmethod
    def get_map_pool(tournament: Tournament) -> list[dict]:
        """Return the merged map pool view for the TOC Map Pool tab.

        Merge strategy (RP-fix — Map Pool UX):
          * Start from the game-level ``GameMapPool`` (apps/games — the
            canonical source). These define WHICH maps exist for the game.
          * For each game map, if the tournament has a corresponding
            ``MapPoolEntry`` (matched by ``map_code``), the row's
            ``is_active`` and ``order`` come from the override; otherwise
            from the game default.
          * Any ``MapPoolEntry`` row that does NOT correspond to a game
            map is treated as a truly custom tournament-only map and is
            appended at the end, eligible for deletion.

        Row shape::

            {
              "id":          "<MapPoolEntry pk>" | "game:<GameMapPool pk>",
              "map_name":    str,
              "map_code":    str,
              "image":       str,    # tournament override URL or empty
              "is_active":   bool,
              "is_competitive": bool,
              "order":       int,
              "source":      "tournament_enabled" | "tournament_disabled"
                           | "game_default"
                           | "custom",          # truly tournament-only
              "has_override": bool,             # True if a MapPoolEntry row exists
              "can_delete":  bool,              # True only for truly custom maps
            }

        Toggle action handles the "first time the organizer touches this
        map" case by creating a ``MapPoolEntry`` mirroring the game
        default. The organizer never deletes the underlying ``GameMapPool``
        entry from here — that's an admin-side responsibility.
        """
        from apps.games.models.map_pool import GameMapPool

        try:
            cfg = tournament.game_match_config
        except GameMatchConfig.DoesNotExist:
            cfg = None

        # Build a lookup of tournament-level overrides keyed by lowercase map_code.
        override_by_code: dict[str, dict] = {}
        if cfg is not None:
            for row in cfg.map_pool.all().order_by("order", "map_name"):
                code = str(row.map_code or "").strip().lower()
                override_by_code[code] = {
                    "id": str(row.id),
                    "map_name": row.map_name,
                    "map_code": row.map_code or "",
                    "image": str(row.image or ""),
                    "is_active": bool(row.is_active),
                    "order": int(row.order or 0),
                }

        out: list[dict] = []
        consumed_codes: set[str] = set()

        # 1. Game-level maps, optionally overlaid by tournament overrides.
        game = getattr(tournament, "game", None)
        if game is not None:
            game_rows = (
                GameMapPool.objects
                .filter(game=game)
                .order_by("order", "map_name")
            )
            for g in game_rows:
                code_l = str(g.map_code or "").strip().lower()
                override = override_by_code.get(code_l)
                if override:
                    consumed_codes.add(code_l)
                    is_active = override["is_active"]
                    source = "tournament_enabled" if is_active else "tournament_disabled"
                    out.append({
                        "id": override["id"],          # real MapPoolEntry id
                        "map_name": override["map_name"] or g.map_name,
                        "map_code": g.map_code or "",
                        "image": override["image"],
                        "is_active": is_active,
                        "is_competitive": bool(g.is_competitive),
                        "order": override["order"] or int(g.order or 0),
                        "source": source,
                        "has_override": True,
                        # Maps that mirror a game default are NEVER deleted
                        # from TOC — only the global game admin can do that.
                        # Toggling instead flips the override's is_active.
                        "can_delete": False,
                    })
                else:
                    out.append({
                        "id": "game:" + str(g.id),    # synthetic
                        "map_name": g.map_name,
                        "map_code": g.map_code or "",
                        "image": "",
                        "is_active": bool(g.is_active),
                        "is_competitive": bool(g.is_competitive),
                        "order": int(g.order or 0),
                        "source": "game_default",
                        "has_override": False,
                        "can_delete": False,
                    })

        # 2. Truly custom tournament maps — those with no game-level match.
        if cfg is not None:
            for row in cfg.map_pool.all().order_by("order", "map_name"):
                code_l = str(row.map_code or "").strip().lower()
                if code_l in consumed_codes:
                    continue
                out.append({
                    "id": str(row.id),
                    "map_name": row.map_name,
                    "map_code": row.map_code or "",
                    "image": str(row.image or ""),
                    "is_active": bool(row.is_active),
                    "is_competitive": True,
                    "order": int(row.order or 0),
                    "source": "custom",
                    "has_override": True,
                    "can_delete": True,
                })

        return out

    @staticmethod
    def _resolve_map_id(map_id: str) -> tuple[str, object]:
        """Classify a map id from the FE.

        Returns ``("custom", MapPoolEntry_pk_str)`` for real override rows,
        or ``("game", GameMapPool_instance)`` for synthetic ``game:<pk>``
        ids (first-time toggle on a game default).

        Raises ``ValueError`` when the id is malformed or the underlying
        row no longer exists.
        """
        from apps.games.models.map_pool import GameMapPool
        raw = str(map_id or "").strip()
        if not raw:
            raise ValueError("Map id is required.")
        if raw.startswith("game:"):
            try:
                gid = int(raw.split(":", 1)[1])
            except (TypeError, ValueError):
                raise ValueError("Invalid game map reference.")
            try:
                game_map = GameMapPool.objects.get(pk=gid)
            except GameMapPool.DoesNotExist:
                raise ValueError("Game map not found.")
            return "game", game_map
        return "custom", raw

    @staticmethod
    def toggle_map(tournament: Tournament, map_id: str, is_active: bool) -> dict:
        """Enable/disable a map for this tournament — game-default safe.

        For a real ``MapPoolEntry`` pk: just flip is_active.
        For a synthetic ``game:<pk>`` id: lazily materialise a
        ``MapPoolEntry`` row that mirrors the game default with the
        requested is_active. Subsequent toggles hit the existing row.

        Returns the resolved row id (always a real ``MapPoolEntry`` pk
        after this call) so the FE can update its local state.
        """
        kind, target = TOCSettingsService._resolve_map_id(map_id)

        if kind == "custom":
            try:
                entry = MapPoolEntry.objects.get(pk=target)
            except MapPoolEntry.DoesNotExist:
                raise ValueError("Map override not found.")
            entry.is_active = bool(is_active)
            entry.save(update_fields=["is_active"])
            return {"id": str(entry.id), "is_active": entry.is_active, "source": (
                "tournament_enabled" if entry.is_active else "tournament_disabled"
            )}

        # game-default path — first time the organizer touches this map.
        game_map = target  # GameMapPool instance
        cfg, _ = GameMatchConfig.objects.get_or_create(tournament=tournament)
        # Idempotent: if a MapPoolEntry already exists with the same code,
        # update it instead of creating a duplicate.
        existing = cfg.map_pool.filter(map_code=game_map.map_code).first()
        if existing:
            existing.is_active = bool(is_active)
            existing.save(update_fields=["is_active"])
            return {"id": str(existing.id), "is_active": existing.is_active, "source": (
                "tournament_enabled" if existing.is_active else "tournament_disabled"
            )}
        entry = MapPoolEntry.objects.create(
            config=cfg,
            map_name=game_map.map_name,
            map_code=game_map.map_code,
            image="",  # game-level images aren't copied; admin uploads tournament image separately
            is_active=bool(is_active),
            order=int(game_map.order or 0),
        )
        return {"id": str(entry.id), "is_active": entry.is_active, "source": (
            "tournament_enabled" if entry.is_active else "tournament_disabled"
        )}

    @staticmethod
    def add_map(tournament: Tournament, data: dict) -> dict:
        cfg, _ = GameMatchConfig.objects.get_or_create(tournament=tournament)
        highest = cfg.map_pool.order_by("-order").values_list("order", flat=True).first() or 0
        entry = MapPoolEntry.objects.create(
            config=cfg,
            map_name=data["map_name"],
            map_code=data.get("map_code", ""),
            image=data.get("image", ""),
            is_active=data.get("is_active", True),
            order=data.get("order", highest + 1),
        )
        return {"id": str(entry.id), "map_name": entry.map_name}

    @staticmethod
    def update_map(map_id: str, data: dict, tournament: Tournament | None = None) -> dict:
        """Update a map override row.

        Synthetic ``game:<pk>`` ids are routed through ``toggle_map`` when
        the only payload field is ``is_active`` (toggle from a game
        default's first interaction). Anything else against a synthetic
        id is rejected — game-level fields are read-only from TOC.
        """
        raw = str(map_id or "").strip()
        if raw.startswith("game:"):
            if tournament is None:
                raise ValueError("Tournament context required to materialise game-default map.")
            # Only the is_active flip is supported for game-default first-touch.
            if set(data.keys()) - {"is_active"}:
                raise ValueError(
                    "Game-default maps cannot be edited from TOC. Toggle "
                    "Enable/Disable instead, or manage the map globally in "
                    "the games admin."
                )
            return TOCSettingsService.toggle_map(tournament, raw, bool(data.get("is_active")))
        try:
            entry = MapPoolEntry.objects.get(pk=raw)
        except MapPoolEntry.DoesNotExist:
            raise ValueError("Map override not found.")
        for field in ("map_name", "map_code", "image", "is_active", "order"):
            if field in data:
                setattr(entry, field, data[field])
        entry.save()
        return {"id": str(entry.id)}

    @staticmethod
    def delete_map(map_id: str) -> dict:
        """Delete a custom MapPoolEntry. Refuses synthetic game-default ids —
        game maps live in apps/games and are not deletable from TOC."""
        raw = str(map_id or "").strip()
        if raw.startswith("game:"):
            raise ValueError(
                "Game-default maps cannot be deleted from TOC. Disable "
                "the map instead, or remove it globally via the games admin."
            )
        MapPoolEntry.objects.filter(pk=raw).delete()
        return {"deleted": True}

    @staticmethod
    def reorder_maps(tournament: Tournament, ordered_ids: list[str]) -> dict:
        """Bulk-reorder map pool by list of IDs in desired order."""
        try:
            cfg = tournament.game_match_config
        except GameMatchConfig.DoesNotExist:
            return {"error": "No game config"}
        with transaction.atomic():
            for idx, mid in enumerate(ordered_ids):
                cfg.map_pool.filter(pk=mid).update(order=idx)
        return {"reordered": len(ordered_ids)}

    # ------------------------------------------------------------------
    # Veto Sessions
    # ------------------------------------------------------------------

    @staticmethod
    def get_veto_session(match_id: str) -> dict | None:
        try:
            vs = MatchVetoSession.objects.get(match_id=match_id)
        except MatchVetoSession.DoesNotExist:
            return None
        return {
            "id": str(vs.id),
            "match_id": str(vs.match_id),
            "veto_type": vs.veto_type,
            "sequence": vs.sequence,
            "picks": vs.picks,
            "current_step": vs.current_step,
            "status": vs.status,
        }

    @staticmethod
    def create_veto_session(match_id: str, data: dict) -> dict:
        vs, created = MatchVetoSession.objects.update_or_create(
            match_id=match_id,
            defaults={
                "veto_type": data.get("veto_type", "standard"),
                "sequence": data.get("sequence", []),
                "picks": [],
                "current_step": 0,
                "status": "pending",
            },
        )
        return {"id": str(vs.id), "created": created}

    @staticmethod
    def advance_veto(match_id: str, pick_data: dict) -> dict:
        """Record a pick/ban and advance the veto session."""
        vs = MatchVetoSession.objects.get(match_id=match_id)
        if vs.status == "completed":
            return {"error": "Veto already completed"}
        picks = vs.picks or []
        picks.append({
            "step": vs.current_step,
            **pick_data,
        })
        vs.picks = picks
        vs.current_step += 1
        if vs.current_step >= len(vs.sequence or []):
            vs.status = "completed"
            vs.completed_at = timezone.now()
        else:
            vs.status = "in_progress"
            if not vs.started_at:
                vs.started_at = timezone.now()
        vs.save()
        return {"current_step": vs.current_step, "status": vs.status, "picks": vs.picks}

    # ------------------------------------------------------------------
    # Server Regions
    # ------------------------------------------------------------------

    @staticmethod
    def get_regions(tournament: Tournament) -> list[dict]:
        return list(
            ServerRegion.objects.filter(tournament=tournament)
            .values("id", "name", "code", "ping_endpoint", "is_active")
            .order_by("name")
        )

    @staticmethod
    def save_region(tournament: Tournament, data: dict) -> dict:
        region_id = data.get("id")
        if region_id:
            ServerRegion.objects.filter(pk=region_id, tournament=tournament).update(
                name=data.get("name", ""),
                code=data.get("code", ""),
                ping_endpoint=data.get("ping_endpoint", ""),
                is_active=data.get("is_active", True),
            )
            return {"id": region_id, "updated": True}
        region = ServerRegion.objects.create(
            tournament=tournament,
            name=data["name"],
            code=data["code"],
            ping_endpoint=data.get("ping_endpoint", ""),
            is_active=data.get("is_active", True),
        )
        return {"id": str(region.id), "created": True}

    @staticmethod
    def delete_region(region_id: str) -> dict:
        ServerRegion.objects.filter(pk=region_id).delete()
        return {"deleted": True}

    # ------------------------------------------------------------------
    # Rulebook Versioning
    # ------------------------------------------------------------------

    @staticmethod
    def get_rulebook_versions(tournament: Tournament) -> list[dict]:
        public_rules = clean_rich_text_source(tournament.rules_text)
        versions = list(
            RulebookVersion.objects.filter(tournament=tournament)
            .values(
                "id", "version", "content", "changelog",
                "is_active", "published_at", "created_at",
            )
            .order_by("-created_at")
        )
        for version in versions:
            version["content_html"] = render_rich_text(version["content"])
            version["matches_public"] = clean_rich_text_source(version["content"]) == public_rules
        return versions

    @staticmethod
    def create_rulebook_version(tournament: Tournament, data: dict, user=None) -> dict:
        rv = RulebookVersion.objects.create(
            tournament=tournament,
            version=data["version"],
            content=clean_rich_text_source(data.get("content", "")),
            changelog=data.get("changelog", ""),
            created_by=user,
        )
        return {"id": str(rv.id), "version": rv.version}

    @staticmethod
    def update_rulebook_version(version_id: str, data: dict) -> dict:
        rv = RulebookVersion.objects.get(pk=version_id)
        for field in ("content", "changelog", "version"):
            if field in data:
                value = clean_rich_text_source(data[field]) if field == "content" else data[field]
                setattr(rv, field, value)
        rv.save()
        return {"id": str(rv.id)}

    @staticmethod
    @transaction.atomic
    def publish_rulebook(version_id: str) -> dict:
        tournament_id = RulebookVersion.objects.values_list("tournament_id", flat=True).get(pk=version_id)
        tournament = Tournament.objects.select_for_update().get(pk=tournament_id)
        rv = RulebookVersion.objects.select_for_update().get(pk=version_id, tournament=tournament)
        rv.publish()
        tournament.rules_text = clean_rich_text_source(rv.content)
        tournament.save(update_fields=["rules_text", "updated_at"])
        return {"id": str(rv.id), "version": rv.version}

    @staticmethod
    def get_consent_count(version_id: str) -> int:
        return RulebookConsent.objects.filter(rulebook_version_id=version_id).count()

    # ------------------------------------------------------------------
    # BR Scoring Matrix
    # ------------------------------------------------------------------

    @staticmethod
    def get_br_scoring(tournament: Tournament) -> dict | None:
        try:
            cfg = tournament.game_match_config
            matrix = cfg.br_scoring
        except (GameMatchConfig.DoesNotExist, BRScoringMatrix.DoesNotExist):
            return None
        return {
            "id": str(matrix.id),
            "placement_points": matrix.placement_points,
            "kill_points": str(matrix.kill_points),
            "tiebreaker_rules": matrix.tiebreaker_rules,
        }

    @staticmethod
    def save_br_scoring(tournament: Tournament, data: dict) -> dict:
        cfg, _ = GameMatchConfig.objects.get_or_create(tournament=tournament)
        matrix, created = BRScoringMatrix.objects.update_or_create(
            config=cfg,
            defaults={
                "placement_points": data.get("placement_points", {}),
                "kill_points": data.get("kill_points", 1),
                "tiebreaker_rules": data.get("tiebreaker_rules", []),
            },
        )
        return {"id": str(matrix.id), "created": created}

    # ------------------------------------------------------------------
    # Payment Methods (TournamentPaymentMethod CRUD)
    # ------------------------------------------------------------------

    @staticmethod
    def get_payment_methods(tournament: Tournament) -> list[dict]:
        """Return all payment methods for the tournament."""
        methods = TournamentPaymentMethod.objects.filter(
            tournament=tournament
        ).order_by("display_order", "method")
        result = []
        for m in methods:
            entry = {
                "id": m.id,
                "method": m.method,
                "is_enabled": m.is_enabled,
                "display_order": m.display_order,
                "account_number": m.get_account_number(),
                "instructions": m.get_instructions(),
            }
            # Add provider-specific fields
            if m.method in ("bkash", "nagad", "rocket"):
                prefix = m.method
                entry.update({
                    f"{prefix}_account_number": getattr(m, f"{prefix}_account_number", ""),
                    f"{prefix}_account_name": getattr(m, f"{prefix}_account_name", ""),
                    f"{prefix}_account_type": getattr(m, f"{prefix}_account_type", "personal"),
                    f"{prefix}_instructions": getattr(m, f"{prefix}_instructions", ""),
                    f"{prefix}_reference_required": getattr(m, f"{prefix}_reference_required", True),
                })
            elif m.method == "bank_transfer":
                entry.update({
                    "bank_name": m.bank_name,
                    "bank_branch": m.bank_branch,
                    "bank_account_number": m.bank_account_number,
                    "bank_account_name": m.bank_account_name,
                    "bank_routing_number": m.bank_routing_number,
                    "bank_swift_code": m.bank_swift_code,
                    "bank_instructions": m.bank_instructions,
                    "bank_reference_required": m.bank_reference_required,
                })
            elif m.method == "deltacoin":
                entry["deltacoin_instructions"] = m.deltacoin_instructions
            result.append(entry)
        return result

    @staticmethod
    @transaction.atomic
    def add_payment_method(tournament: Tournament, data: dict) -> dict:
        """Create a new payment method for the tournament."""
        method = data.get("method", "deltacoin")
        # Get next display order
        highest = (
            TournamentPaymentMethod.objects.filter(tournament=tournament)
            .order_by("-display_order")
            .values_list("display_order", flat=True)
            .first()
        ) or 0
        kwargs = {
            "tournament": tournament,
            "method": method,
            "is_enabled": data.get("is_enabled", True),
            "display_order": highest + 1,
        }
        # Provider-specific fields
        if method in ("bkash", "nagad", "rocket"):
            for suffix in ("account_number", "account_name", "account_type", "instructions", "reference_required"):
                key = f"{method}_{suffix}"
                if key in data:
                    kwargs[key] = data[key]
        elif method == "bank_transfer":
            for field in ("bank_name", "bank_branch", "bank_account_number",
                          "bank_account_name", "bank_routing_number", "bank_swift_code",
                          "bank_instructions", "bank_reference_required"):
                if field in data:
                    kwargs[field] = data[field]
        elif method == "deltacoin":
            if "deltacoin_instructions" in data:
                kwargs["deltacoin_instructions"] = data["deltacoin_instructions"]

        pm = TournamentPaymentMethod(**kwargs)
        pm.full_clean(validate_unique=False)
        pm.save()
        return {"id": pm.id, "method": pm.method}

    @staticmethod
    def update_payment_method(tournament: Tournament, payment_method_id: int, data: dict) -> dict:
        """Update an existing payment method for the tournament."""
        try:
            pm = TournamentPaymentMethod.objects.get(pk=payment_method_id, tournament=tournament)
        except TournamentPaymentMethod.DoesNotExist:
            return {"error": "Payment method not found."}

        updatable = {"is_enabled", "display_order"}

        if pm.method in ("bkash", "nagad", "rocket"):
            prefix = pm.method
            updatable.update({
                f"{prefix}_account_number",
                f"{prefix}_account_name",
                f"{prefix}_account_type",
                f"{prefix}_instructions",
                f"{prefix}_reference_required",
            })
        elif pm.method == "bank_transfer":
            updatable.update({
                "bank_name",
                "bank_branch",
                "bank_account_number",
                "bank_account_name",
                "bank_routing_number",
                "bank_swift_code",
                "bank_instructions",
                "bank_reference_required",
            })
        elif pm.method == "deltacoin":
            updatable.add("deltacoin_instructions")

        changed = []
        for key, value in data.items():
            if key in updatable and hasattr(pm, key):
                setattr(pm, key, value)
                changed.append(key)

        if changed:
            pm.full_clean(validate_unique=False)
            pm.save(update_fields=changed + ["updated_at"])

        return {"id": pm.id, "method": pm.method, "updated_fields": changed}

    @staticmethod
    def delete_payment_method(tournament: Tournament, payment_method_id: int) -> dict:
        deleted, _ = TournamentPaymentMethod.objects.filter(
            tournament=tournament, pk=payment_method_id
        ).delete()
        return {"deleted": bool(deleted)}

    # ------------------------------------------------------------------
    # File Upload (banner_image, thumbnail_image, rules_pdf, terms_pdf)
    # ------------------------------------------------------------------

    @staticmethod
    def upload_file(tournament: Tournament, field_name: str, uploaded_file) -> dict:
        """Save an uploaded file to the specified ImageField/FileField on the tournament."""
        allowed_fields = {"banner_image", "thumbnail_image", "rules_pdf", "terms_pdf"}
        if field_name not in allowed_fields:
            return {"error": f"Field '{field_name}' is not an allowed upload target."}
        if not hasattr(tournament, field_name):
            return {"error": f"Tournament model has no field '{field_name}'."}

        if field_name in {"banner_image", "thumbnail_image"}:
            try:
                validate_image_upload(uploaded_file)
            except DjangoValidationError as exc:
                return {"error": "Use a JPG, PNG, GIF or WebP image." if exc.code == "invalid_file_type" else " ".join(exc.messages)}

        elif uploaded_file.size > 10 * 1024 * 1024 or uploaded_file.read(5) != b"%PDF-":
            return {"error": "Use a PDF file up to 10 MB."}
        uploaded_file.seek(0)

        file_field = getattr(tournament, field_name)
        file_field.save(uploaded_file.name, uploaded_file, save=False)
        tournament.save(update_fields=[field_name, "updated_at"])

        return {
            "field": field_name,
            "url": getattr(tournament, field_name).url,
            "filename": uploaded_file.name,
        }
