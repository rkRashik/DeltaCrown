"""Lobbies: room codes for upcoming matches, and the rules every match room follows."""

from django.core.cache import cache

from apps.tournaments.models.match import Match
from apps.tournaments.models.tournament import Tournament
from apps.tournaments.services.match_lobby_service import public_lobby_info


class TOCLobbyService:
    @staticmethod
    def get_lobby_dashboard(tournament: Tournament) -> dict:
        from apps.tournaments.services.participant_identity import ParticipantIdentityService
        from apps.tournaments.views.match_room import _get_credential_schema_for_game

        config = tournament.config or {}
        lobby_config = config.get("lobby", {})
        upcoming = list(Match.objects.filter(
            tournament=tournament, is_deleted=False, state__in=["scheduled", "check_in", "ready", "live"],
        ).order_by("scheduled_time", "round_number", "match_number"))
        names = ParticipantIdentityService.names(tournament, [i for m in upcoming for i in (m.participant1_id, m.participant2_id)])
        matches = []
        for m in upcoming:
            info = public_lobby_info(m.lobby_info)
            matches.append({
                "id": m.id, "round": m.round_number, "number": m.match_number, "state": m.state,
                "p1": names.get(m.participant1_id) or m.participant1_name or "TBD", "p2": names.get(m.participant2_id) or m.participant2_name or "TBD", "time": m.scheduled_time,
                "values": {key: str(info.get(key) or "") for key in ("lobby_code", "password", "map", "server", "game_mode", "notes")},
            })

        lobby_policy = config.get("lobby_policy", {}) if isinstance(config.get("lobby_policy"), dict) else {}

        # Per-game capabilities to know what controls are even applicable.
        try:
            from apps.tournaments.api.toc.settings_service import TOCSettingsService
            capabilities = TOCSettingsService._lobby_capabilities_for_tournament(tournament)
        except Exception:
            capabilities = {}

        # Veto timer defaults — pulled from VetoConfiguration if available, else fall back.
        veto_seconds_default = 30
        veto_auto_pick_default = True
        try:
            game = getattr(tournament, "game", None)
            if game is not None:
                from apps.games.models.rules import VetoConfiguration
                veto_cfg = (
                    VetoConfiguration.objects
                    .filter(game=game, is_active=True)
                    .order_by("-priority")
                    .first()
                )
                if veto_cfg:
                    veto_seconds_default = int(veto_cfg.time_per_action_seconds or 30)
                    veto_auto_pick_default = bool(veto_cfg.auto_random_on_timeout)
        except Exception:
            pass

        coin_toss_actor = str(lobby_config.get("coin_toss_actor", "host")).lower()
        if coin_toss_actor not in ("host", "either", "staff"):
            coin_toss_actor = "host"

        credentials_owner = str(
            lobby_policy.get("credential_policy")
            or lobby_config.get("credentials_owner")
            or "host"
        ).lower()
        if credentials_owner not in ("host", "organizer", "staff"):
            credentials_owner = "host"

        return {
            "matches": matches,
            "fields": _get_credential_schema_for_game(tournament.game.slug if tournament.game else ""),
            "config": {
                "auto_create": bool(lobby_config.get("auto_create", False)),
                "require_coin_toss": bool(lobby_policy.get("require_coin_toss", capabilities.get("default_require_coin_toss", True))),
                "coin_toss_actor": coin_toss_actor,
                "require_map_veto": bool(lobby_policy.get("require_map_veto", capabilities.get("default_require_map_veto", True))),
                "map_veto_seconds": int(lobby_config.get("map_veto_seconds", veto_seconds_default)),
                "map_veto_auto_pick": bool(lobby_config.get("map_veto_auto_pick", veto_auto_pick_default)),
                "credentials_owner": credentials_owner,
                "require_match_evidence": bool(lobby_policy.get("require_match_evidence", False)),
            },
            "capabilities": {
                "supports_coin_toss": bool(capabilities.get("supports_coin_toss", True)),
                "supports_map_veto": bool(capabilities.get("supports_map_veto", True)),
            },
        }

    @staticmethod
    def update_lobby_config(tournament: Tournament, data: dict) -> dict:
        """Update lobby configuration — game-aware, multi-section.

        Persists to both ``config['lobby']`` (lobby-tab-owned settings) and
        ``config['lobby_policy']`` (registration-tab-owned settings) so the
        two sections never drift out of sync.
        """
        config = tournament.config if isinstance(tournament.config, dict) else {}
        lobby = config.get("lobby", {}) if isinstance(config.get("lobby"), dict) else {}
        lobby_policy = config.get("lobby_policy", {}) if isinstance(config.get("lobby_policy"), dict) else {}

        def _coerce_bool(val):
            if isinstance(val, bool):
                return val
            if isinstance(val, str):
                return val.strip().lower() in {"1", "true", "yes", "on"}
            return bool(val)

        def _coerce_int(val, default=0):
            try:
                return max(0, int(val))
            except (TypeError, ValueError):
                return default

        # ── Existing lobby-section keys ────────────────────────────────────
        if "auto_create" in data:
            lobby["auto_create"] = _coerce_bool(data["auto_create"])
        if "map_veto_seconds" in data:
            lobby["map_veto_seconds"] = min(300, max(5, _coerce_int(data["map_veto_seconds"], 30)))

        # ── Coin toss ──────────────────────────────────────────────────────
        if "require_coin_toss" in data:
            lobby_policy["require_coin_toss"] = _coerce_bool(data["require_coin_toss"])
        if "coin_toss_actor" in data:
            actor = str(data["coin_toss_actor"] or "host").strip().lower()
            if actor not in ("host", "either", "staff"):
                actor = "host"
            lobby["coin_toss_actor"] = actor

        # ── Map veto ───────────────────────────────────────────────────────
        if "require_map_veto" in data:
            lobby_policy["require_map_veto"] = _coerce_bool(data["require_map_veto"])
        if "map_veto_auto_pick" in data:
            lobby["map_veto_auto_pick"] = _coerce_bool(data["map_veto_auto_pick"])

        # ── Credentials ────────────────────────────────────────────────────
        # Mirror the same key both ways: lobby.credentials_owner ↔ lobby_policy.credential_policy.
        # The match-room renderer reads from lobby_policy.credential_policy so we keep that
        # as the source of truth, with lobby.credentials_owner as a convenience mirror.
        if "credentials_owner" in data:
            owner = str(data["credentials_owner"] or "host").strip().lower()
            if owner not in ("host", "organizer", "staff"):
                owner = "host"
            lobby["credentials_owner"] = owner
            lobby_policy["credential_policy"] = owner

        # ── Result submission ──────────────────────────────────────────────
        if "require_match_evidence" in data:
            lobby_policy["require_match_evidence"] = _coerce_bool(data["require_match_evidence"])

        config["lobby"] = lobby
        config["lobby_policy"] = lobby_policy
        tournament.config = config
        tournament.save(update_fields=["config", "updated_at"])

        cache.delete(f"toc:stamp:lobby:{tournament.id}")
        return lobby
