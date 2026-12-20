"""
Group Draw Ceremony WebSocket Consumer

Interactive group draw ceremony with organizer control and public spectator broadcast.
Spec: docs/architecture/LIVE_DRAW_DIRECTOR.md

URL route: ws/tournament/<tournament_id>/group-draw/
Channel group: live_group_draw_{tournament_id}

Actions (organizer only):
    init_draw       — Initialize draw session with participant queue
    draw_next       — Draw next player from queue, assign to group
    draw_all        — Auto-draw all remaining players at once
    undo_last       — Pull last drawn player back into queue
    assign_override — Move last-drawn player to a different group
    finalize_draw   — Commit assignments to DB, generate matches
    abort_draw      — Discard session without committing

Broadcast events:
    draw_session_open    — Session created, groups & total announced
    draw_session_snapshot— Full session state on reconnect
    player_drawn         — Single player drawn and assigned to group
    draw_undone          — Last drawn player returned to queue
    viewer_count         — Number of active WebSocket viewers
    draw_complete        — All players drawn & committed to DB
    draw_aborted         — Session discarded by organizer
"""
import hashlib
import json
import logging
import random
import re
from urllib.parse import urlsplit
import uuid

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

DRAW_SESSION_TTL = 60 * 60 * 4  # 4 hours

# Soundtrack keys. The first three are the shipped scores; the legacy synthesized names keep old sessions valid.
AUDIO_TRACK_ALIASES = {
    "championship": "championship", "arena": "arena", "suspense": "suspense",
    "ceremony": "championship", "ambient": "suspense",
}
AUDIO_VOICE_STYLES = ("sports", "esports", "calm")
PRIVATE_DRAW_KEYS = frozenset({"user_id", "organizer_id", "organization_id"})


def sanitize_broadcast_config(value):
    """Public presentation preferences only; never forward arbitrary client data."""
    value = value if isinstance(value, dict) else {}
    result = {}
    accent = value.get("accent_color")
    if isinstance(accent, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        result["accent_color"] = accent
    bg = value.get("background_url")
    if isinstance(bg, str) and len(bg) <= 2048 and not any(c in bg for c in ('"', "'", "(", ")", "\\", "\r", "\n")):
        try:
            url = urlsplit(bg)
            if (url.scheme == "https" and url.hostname and not url.username and not url.password) or (not url.scheme and not url.netloc and bg.startswith("/") and not bg.startswith("//")):
                result["background_url"] = bg
        except ValueError:
            pass
    audio = value.get("audio")
    audio = audio if isinstance(audio, dict) else {}
    def level(key, default, low=0, high=1):
        v = audio.get(key)
        return max(low, min(high, v)) if type(v) in (int, float) and low <= v <= high else default
    track = AUDIO_TRACK_ALIASES.get(audio.get("track"), "championship")
    voice_style = audio.get("voiceStyle")
    result["audio"] = {
        "music": audio.get("music") is True,
        "voice": audio.get("voice") is True,
        "sfx": audio.get("sfx") is not False,
        "musicVol": level("musicVol", .35),
        "track": track,
        "voiceVol": level("voiceVol", 1),
        "rate": level("rate", .95, .7, 1.3),
        "lang": "bn" if audio.get("lang") == "bn" else "en",
        "voiceStyle": voice_style if voice_style in AUDIO_VOICE_STYLES else "sports",
    }
    delay_raw = value.get("reveal_delay_s")
    if isinstance(delay_raw, (int, float)) and not isinstance(delay_raw, bool) and 0 <= delay_raw <= 15:
        result["reveal_delay_s"] = int(delay_raw)
    else:
        result["reveal_delay_s"] = 0
    return result


def redact_for_public(value):
    """Drop internal identifiers from anything sent to a non-organizer socket.

    Viewers match their own place through ``registration_id`` (authoritative, server-rendered per user);
    ``user_id`` is an internal draw key and doubles as a team id for team events, so it stays private.
    """
    if isinstance(value, dict):
        return {k: redact_for_public(v) for k, v in value.items() if k not in PRIVATE_DRAW_KEYS}
    if isinstance(value, list):
        return [redact_for_public(v) for v in value]
    return value


class GroupDrawConsumer(AsyncJsonWebsocketConsumer):
    """Interactive group draw ceremony consumer."""

    # ------------------------------------------------------------------ #
    # Connection lifecycle
    # ------------------------------------------------------------------ #

    async def connect(self):
        self.tournament_id = self.scope["url_route"]["kwargs"]["tournament_id"]
        self.group_name = f"live_group_draw_{self.tournament_id}"
        self.user = self.scope.get("user")

        self.is_org = await self._is_organizer()
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

        # Track viewer count
        await self._incr_viewers(1)
        await self._broadcast_viewer_count()

        await self._send_snapshot()

    async def _reconcile_unstarted_session(self, session):
        """Sync unstarted draw_session metadata with current DB groups and roster."""
        if not session or session.get("finalized"):
            return session
        if int(session.get("drawn_count") or 0) > 0 or session.get("draw_log"):
            return session

        groups_info = await self._get_groups()
        participants = await self._get_confirmed_participants()
        changed = False

        if groups_info:
            new_names = [g["name"] for g in groups_info]
            new_size = max(g["max_participants"] for g in groups_info)
            if (
                session.get("groups_info") != groups_info
                or session.get("groups") != new_names
                or session.get("group_size") != new_size
            ):
                session["groups_info"] = groups_info
                session["groups"] = new_names
                session["group_size"] = new_size
                session["assignments"] = {g: [] for g in new_names}
                session["next_group_index"] = 0
                changed = True

        cur_reg_ids = {p.get("registration_id") for p in session.get("queue", []) if p.get("registration_id")}
        db_reg_ids = {p.get("registration_id") for p in participants if p.get("registration_id")}
        if cur_reg_ids != db_reg_ids or session.get("total") != len(participants):
            random.shuffle(participants)
            session["queue"] = participants
            session["total"] = len(participants)
            changed = True

        if changed:
            await self._save_session(session)
        return session

    async def _send_snapshot(self):
        session = await self._get_session()
        if session:
            session = await self._reconcile_unstarted_session(session)
            snapshot = self._sanitize_session(session)
        else:
            snapshot = await self._committed_snapshot()
        ceremony = await self._build_ceremony_payload()
        await self.send_json({
            "type": "draw_session_snapshot",
            "session": snapshot,
            "ceremony": ceremony,
        })

    async def send_json(self, content, close=False):
        # Every outgoing frame passes here: viewers never receive internal ids.
        if not getattr(self, "is_org", False):
            content = redact_for_public(content)
        await super().send_json(content, close=close)

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.group_name, self.channel_name)
        await self._incr_viewers(-1)
        await self._broadcast_viewer_count()

    # ------------------------------------------------------------------ #
    # Action router
    # ------------------------------------------------------------------ #

    async def receive_json(self, content, **kwargs):
        action = content.get("action")
        if action == "snapshot":
            await self._send_snapshot()
            return
        handlers = {
            "init_draw": self._handle_init_draw,
            "draw_next": self._handle_draw_next,
            "draw_all": self._handle_draw_all,
            "undo_last": self._handle_undo_last,
            "manual_assign": self._handle_manual_assign,
            "assign_override": self._handle_assign_override,
            "finalize_draw": self._handle_finalize_draw,
            "abort_draw": self._handle_abort_draw,
            "update_broadcast": self._handle_update_broadcast,
            "set_scene": self._handle_set_scene,
            "save_pre_draw_schedule": self._handle_save_pre_draw_schedule,
            "save_ceremony_copy": self._handle_save_ceremony_copy,
        }
        handler = handlers.get(action)
        if handler is None:
            await self.send_json({"type": "error", "message": f"Unknown action: {action}"})
            return

        # All write actions require organizer auth
        if not await self._is_organizer():
            await self.send_json({"type": "error", "message": "Organizer only."})
            return

        # Cache writes must not interleave when two organizer tabs use the same draw.
        lock_key = f"draw_writer:{self.tournament_id}"
        owner = uuid.uuid4().hex
        if not await database_sync_to_async(cache.add)(lock_key, owner, 120):
            await self.send_json({"type": "error", "message": "Another draw action is still finishing."})
            await self._send_snapshot()
            return
        try:
            await handler(content)
        finally:
            if await database_sync_to_async(cache.get)(lock_key) == owner:
                await database_sync_to_async(cache.delete)(lock_key)

    # ------------------------------------------------------------------ #
    # Action handlers
    # ------------------------------------------------------------------ #

    async def _handle_init_draw(self, content):
        """Initialize a draw session. Builds participant queue and group grid.

        Accepts optional configuration:
            group_architecture: {"num_groups": int, "group_size": int, "advancement_count": int}
            pot_config: list of {"pot": int, "user_ids": [int, ...]}
            fill_strategy: "round_robin" (default) | "sequential"
            prevent_region_clash: bool (default False)
        """
        # Prevent double-init
        existing = await self._get_session()
        if existing and not existing.get("finalized"):
            await self.send_json({
                "type": "error",
                "message": "A draw session is already active. Abort it first.",
            })
            return

        if await self._draw_committed():
            await self.send_json({
                "type": "error",
                "message": "Groups are already drawn. Reset the group stage before drawing again.",
            })
            return

        # Load confirmed participants
        participants = await self._get_confirmed_participants()
        if not participants:
            await self.send_json({
                "type": "error",
                "message": "No confirmed participants to draw.",
            })
            return

        minimum = await self._minimum_participants()
        if len(participants) < minimum:
            await self.send_json({
                "type": "error",
                "message": f"{len(participants)} confirmed; this event needs at least {minimum} to start.",
            })
            return

        # ── Group Architecture: Create/update groups if config provided ──
        arch = content.get("group_architecture")
        if arch:
            num_groups = int(arch.get("num_groups", 0))
            g_size = int(arch.get("group_size", 4))
            adv_count = int(arch.get("advancement_count", 2))
            total_slots = num_groups * g_size
            if num_groups < 1 or g_size < 2:
                await self.send_json({
                    "type": "error",
                    "message": "Invalid group architecture: need at least 1 group with 2 slots.",
                })
                return
            if total_slots < len(participants):
                await self.send_json({
                    "type": "error",
                    "message": f"Not enough group slots ({total_slots}) for {len(participants)} participants. "
                               f"Increase groups or group size.",
                })
                return
            if adv_count >= g_size:
                await self.send_json({
                    "type": "error",
                    "message": f"Advancement count ({adv_count}) must be less than group size ({g_size}).",
                })
                return
            await self._ensure_group_architecture(num_groups, g_size, adv_count)

        # Load group configuration
        groups_info = await self._get_groups()
        if not groups_info:
            await self.send_json({
                "type": "error",
                "message": "No groups configured. Configure groups first.",
            })
            return

        group_names = [g["name"] for g in groups_info]
        group_size = max(g["max_participants"] for g in groups_info) if groups_info else 4

        # ── Parse draw configuration ──
        pot_config = content.get("pot_config")          # [{pot:1, user_ids:[...]}, ...]
        fill_strategy = content.get("fill_strategy", "random")  # "random" | "round_robin" | "sequential"
        if fill_strategy not in ("random", "round_robin", "sequential"):
            fill_strategy = "random"
        prevent_region_clash = content.get("prevent_region_clash", False)
        broadcast_config = sanitize_broadcast_config(content.get("broadcast_config"))
        org_constraint = content.get("org_constraint")      # {max_per_group: int} or None
        locked_seeds = content.get("locked_seeds")          # [{user_id, group_index, slot_index}] or None

        # ── Build queue ──
        if pot_config:
            # Pot-ordered queue: shuffle within each pot, then interleave
            # so draw_next with round-robin fill guarantees 1 per pot per group
            pot_lookup = {}  # user_id → pot number
            for pot_def in pot_config:
                pot_num = pot_def.get("pot", 0)
                for uid in pot_def.get("user_ids", []):
                    pot_lookup[uid] = pot_num

            # Tag participants with pot info
            for p in participants:
                p["pot"] = pot_lookup.get(p["user_id"], 0)

            # Group by pot, shuffle within each pot
            pots = {}
            unassigned = []
            for p in participants:
                pot_num = p.get("pot", 0)
                if pot_num > 0:
                    pots.setdefault(pot_num, []).append(p)
                else:
                    unassigned.append(p)

            for pot_players in pots.values():
                random.shuffle(pot_players)
            random.shuffle(unassigned)

            # Interleave: Pot 1 first, then Pot 2, etc.
            # This ensures round-robin fill places one from each pot per group
            queue = []
            sorted_pots = sorted(pots.keys())
            for pot_num in sorted_pots:
                queue.extend(pots[pot_num])
            queue.extend(unassigned)
        else:
            # Pure random
            random.shuffle(participants)
            queue = participants

        session = {
            "tournament_id": self.tournament_id,
            "organizer_id": self.user.id if self.user else None,
            "groups": group_names,
            "groups_info": groups_info,
            "group_size": group_size,
            "queue": queue,
            "assignments": {g: [] for g in group_names},
            "draw_log": [],           # ordered list of (player, group) for undo
            "next_group_index": 0,
            "drawn_count": 0,
            "total": len(queue),
            "fill_strategy": fill_strategy,
            "pot_config": pot_config,
            "prevent_region_clash": prevent_region_clash,
            "broadcast_config": broadcast_config,
            "org_constraint": org_constraint,
            "started_at": timezone.now().isoformat(),
            "finalized": False,
        }

        # ── Process locked seeds: pre-assign teams to specific slots ──
        if locked_seeds:
            locked_user_ids = set()
            for seed in locked_seeds:
                uid = seed.get("user_id")
                g_idx = seed.get("group_index", 0)
                if uid is None or g_idx is None:
                    continue
                if g_idx < 0 or g_idx >= len(group_names):
                    continue
                target_g = group_names[g_idx]
                # Find the player in queue and move to assignment
                for i, p in enumerate(session["queue"]):
                    if p.get("user_id") == uid:
                        player = session["queue"].pop(i)
                        session["assignments"][target_g].append(player)
                        session["draw_log"].append({"player": player, "group": target_g, "locked": True})
                        session["drawn_count"] += 1
                        locked_user_ids.add(uid)
                        break

            # Recompute group index after pre-placed seeds
            if locked_user_ids:
                self._recompute_group_index(session, fill_strategy)
                session["total"] = len(session["queue"]) + session["drawn_count"]

        await self._save_session(session)
        await self._set_scene_state("draw", paused=False)

        await self._notify_hub_draw_state()

        # Build queue data for spectator roulette pool and director queue
        queue_data = [
            {
                "user_id": p.get("user_id"),
                "registration_id": p.get("registration_id"),
                "name": p.get("name", ""),
                "display_name": p.get("display_name", p.get("name", "")),
                "avatar_url": p.get("avatar_url", ""),
            }
            for p in queue
        ]

        # Broadcast draw_session_open
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.session_open",
            "tournament_id": self.tournament_id,
            "total": session["total"],
            "groups": group_names,
            "group_size": group_size,
            "fill_strategy": fill_strategy,
            "pot_config": pot_config,
            "started_at": session["started_at"],
            "queue": queue_data,
            "broadcast_config": broadcast_config,
            "pre_assigned": session["assignments"] if session["drawn_count"] > 0 else None,
        })

    async def _handle_draw_next(self, content):
        """Pop next player from queue and assign to current group.

        Supports fill strategies:
        - round_robin: Slot 1 in all groups, then Slot 2, etc.
        - sequential: Fill Group A completely, then Group B, etc.
        """
        session = await self._get_session()
        if not session:
            await self.send_json({"type": "error", "message": "No active draw session."})
            return
        if not session["queue"]:
            await self.send_json({
                "type": "error",
                "message": "Draw queue is empty. Call finalize_draw.",
            })
            return

        # Pop next player
        player = session["queue"].pop(0)

        # Determine target group based on fill strategy
        fill_strategy = session.get("fill_strategy", "round_robin")
        target_group = self._pick_target_group(session, fill_strategy, player=player)

        if target_group is None:
            await self.send_json({"type": "error", "message": "All groups are full."})
            session["queue"].insert(0, player)
            await self._save_session(session)
            return

        session["assignments"][target_group].append(player)

        # Record in draw log for undo
        draw_log = session.setdefault("draw_log", [])
        draw_log.append({"player": player, "group": target_group})

        # Advance group pointer
        self._advance_group_index(session, fill_strategy)

        session["drawn_count"] += 1
        await self._save_session(session)

        # Broadcast player_drawn
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.player_drawn",
            "player": player,
            "assigned_group": target_group,
            "group_slot": len(session["assignments"][target_group]),
            "group_count": len(session["assignments"][target_group]),
            "drawn_count": session["drawn_count"],
            "remaining": len(session["queue"]),
            "total": session["total"],
        })

    async def _handle_draw_all(self, content):
        """Auto-draw all remaining players at once (fast-forward)."""
        session = await self._get_session()
        if not session:
            await self.send_json({"type": "error", "message": "No active draw session."})
            return
        if not session["queue"]:
            await self.send_json({"type": "error", "message": "Queue already empty."})
            return

        fill_strategy = session.get("fill_strategy", "round_robin")
        results = []

        while session["queue"]:
            player = session["queue"].pop(0)
            target_group = self._pick_target_group(session, fill_strategy, player=player)
            if target_group is None:
                session["queue"].insert(0, player)
                break
            session["assignments"][target_group].append(player)
            draw_log = session.setdefault("draw_log", [])
            draw_log.append({"player": player, "group": target_group})
            self._advance_group_index(session, fill_strategy)
            session["drawn_count"] += 1
            results.append({
                "player": player,
                "assigned_group": target_group,
                "group_slot": len(session["assignments"][target_group]),
            })

        await self._save_session(session)

        # Broadcast bulk draw result
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.bulk_drawn",
            "session": self._sanitize_session(session),
            "results": results,
            "drawn_count": session["drawn_count"],
            "remaining": len(session["queue"]),
            "total": session["total"],
        })

    async def _handle_undo_last(self, content):
        """Pull the last drawn player back into the front of the queue."""
        session = await self._get_session()
        if not session:
            await self.send_json({"type": "error", "message": "No active draw session."})
            return

        draw_log = session.get("draw_log", [])
        if not draw_log:
            await self.send_json({"type": "error", "message": "Nothing to undo."})
            return

        last_entry = draw_log.pop()
        player = last_entry["player"]
        group = last_entry["group"]

        # Remove player from group assignments
        group_players = session["assignments"].get(group, [])
        for i in range(len(group_players) - 1, -1, -1):
            if group_players[i].get("user_id") == player.get("user_id"):
                group_players.pop(i)
                break

        # Put player back at front of queue
        session["queue"].insert(0, player)
        session["drawn_count"] = max(0, session["drawn_count"] - 1)

        # Recompute group index
        fill_strategy = session.get("fill_strategy", "round_robin")
        self._recompute_group_index(session, fill_strategy)

        await self._save_session(session)

        # Broadcast undo event
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.draw_undone",
            "session": self._sanitize_session(session),
            "player": player,
            "from_group": group,
            "drawn_count": session["drawn_count"],
            "remaining": len(session["queue"]),
            "total": session["total"],
        })

    async def _handle_manual_assign(self, content):
        """Pick a specific player from the queue and assign to a chosen group.

        Sent by the Director in Manual Pick mode. Unlike ``draw_next`` which
        pops from the front of the queue and round-robins, this lets the
        organizer choose *who* goes *where*.  The broadcast event is the same
        ``player_drawn`` so Director and Spectator UIs behave uniformly.
        """
        session = await self._get_session()
        if not session:
            await self.send_json({"type": "error", "message": "No active draw session."})
            return

        player_user_id = content.get("player_user_id")
        target_group = content.get("target_group")

        if not player_user_id or not target_group:
            await self.send_json({
                "type": "error",
                "message": "manual_assign requires player_user_id and target_group.",
            })
            return

        if target_group not in session["groups"]:
            await self.send_json({"type": "error", "message": f"Invalid group: {target_group}"})
            return

        if len(session["assignments"].get(target_group, [])) >= session["group_size"]:
            await self.send_json({"type": "error", "message": f"{target_group} is already full."})
            return

        # Find and remove the player from the queue
        found_idx = None
        for i, p in enumerate(session["queue"]):
            if p.get("user_id") == player_user_id:
                found_idx = i
                break

        if found_idx is None:
            await self.send_json({"type": "error", "message": "Player not found in queue."})
            return

        player = session["queue"].pop(found_idx)
        session["assignments"][target_group].append(player)
        session["drawn_count"] += 1

        # Record in draw log for undo
        draw_log = session.setdefault("draw_log", [])
        draw_log.append({"player": player, "group": target_group})

        # Recompute next_group_index (find first non-full group)
        session["next_group_index"] = 0
        for i, g in enumerate(session["groups"]):
            if len(session["assignments"][g]) < session["group_size"]:
                session["next_group_index"] = i
                break
            session["next_group_index"] = i + 1

        await self._save_session(session)

        # Broadcast player_drawn (same event as draw_next for uniform UI)
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.player_drawn",
            "player": player,
            "assigned_group": target_group,
            "group_slot": len(session["assignments"][target_group]),
            "group_count": len(session["assignments"][target_group]),
            "drawn_count": session["drawn_count"],
            "remaining": len(session["queue"]),
            "total": session["total"],
            "manual": True,
        })

    async def _handle_assign_override(self, content):
        """Override group assignment for the last drawn player."""
        session = await self._get_session()
        if not session:
            await self.send_json({"type": "error", "message": "No active draw session."})
            return

        player_user_id = content.get("player_user_id")
        target_group = content.get("target_group")

        if target_group not in session["groups"]:
            await self.send_json({"type": "error", "message": f"Invalid group: {target_group}"})
            return

        if len(session["assignments"].get(target_group, [])) >= session["group_size"]:
            await self.send_json({"type": "error", "message": f"{target_group} is already full."})
            return

        # Find and remove player from current assignment
        found = False
        old_group = None
        for group_name, players in session["assignments"].items():
            for i, p in enumerate(players):
                if p.get("user_id") == player_user_id or p.get("registration_id") == player_user_id:
                    player = players.pop(i)
                    old_group = group_name
                    found = True
                    break
            if found:
                break

        if not found:
            await self.send_json({"type": "error", "message": "Player not found in assignments."})
            return

        # Assign to new group
        session["assignments"][target_group].append(player)

        # Recompute next_group_index (find first non-full group)
        session["next_group_index"] = 0
        for i, g in enumerate(session["groups"]):
            if len(session["assignments"][g]) < session["group_size"]:
                session["next_group_index"] = i
                break
            session["next_group_index"] = i + 1

        await self._save_session(session)

        # Broadcast override event
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.player_override",
            "session": self._sanitize_session(session),
            "player": player,
            "old_group": old_group,
            "new_group": target_group,
            "drawn_count": session["drawn_count"],
            "remaining": len(session["queue"]),
        })

    async def _handle_finalize_draw(self, content):
        """Commit draw assignments to database and generate group matches."""
        session = await self._get_session()
        if not session:
            await self.send_json({"type": "error", "message": "No active draw session."})
            return
        if session["queue"]:
            await self.send_json({
                "type": "error",
                "message": f"{len(session['queue'])} players still undrawn.",
            })
            return

        assignments = session["assignments"]

        # Compute tamper-evident hash
        canonical = json.dumps(assignments, sort_keys=True, ensure_ascii=True)
        seed_hash = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()

        # Commit assignments to DB
        try:
            result = await self._commit_assignments(assignments, session.get("groups_info", []))
        except ValueError as exc:
            await self.send_json({"type": "error", "message": str(exc)})
            await self._send_snapshot()
            return

        session.update(
            finalized=True,
            seed_hash=seed_hash,
            total_matches=result["total_matches"],
            scheduled_matches=result.get("scheduled_matches", 0),
        )
        await self._delete_session()

        await self._notify_hub_draw_state()
        fresh_ceremony = await self._build_ceremony_payload()

        # The final event is a complete state transfer, even for a client that missed a reveal.
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.draw_complete",
            "session": self._sanitize_session(session),
            "seed_hash": seed_hash,
            "total_assigned": result["total_assigned"],
            "total_matches": result["total_matches"],
            "scheduled_matches": result.get("scheduled_matches", 0),
            "ceremony": fresh_ceremony,
        })

    async def _handle_update_broadcast(self, content):
        """Organizer changes music, voice or volume mid-ceremony; every viewer follows the new setting."""
        session = await self._get_session()
        if not session:
            await self.send_json({"type": "error", "message": "No active draw session."})
            return
        config = sanitize_broadcast_config(content.get("broadcast_config"))
        session["broadcast_config"] = config
        await self._save_session(session)
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.broadcast_update", "broadcast_config": config,
        })

    async def _handle_abort_draw(self, content):
        """Discard the active draw session without committing."""
        await self._delete_session()
        await self._notify_hub_draw_state()
        reason = content.get("reason", "Organizer aborted the draw.")
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.draw_aborted",
            "reason": reason,
        })

    # ------------------------------------------------------------------ #
    # Channel layer event handlers
    # ------------------------------------------------------------------ #

    async def group_draw_session_open(self, event):
        await self.send_json({**event, "type": "draw_session_open"})

    async def group_draw_player_drawn(self, event):
        await self.send_json({**event, "type": "player_drawn"})

    async def group_draw_player_override(self, event):
        await self.send_json({**event, "type": "player_override"})

    async def group_draw_draw_complete(self, event):
        await self.send_json({**event, "type": "draw_complete"})

    async def group_draw_draw_aborted(self, event):
        await self.send_json({**event, "type": "draw_aborted"})

    async def group_draw_bulk_drawn(self, event):
        await self.send_json({**event, "type": "bulk_drawn"})

    async def group_draw_draw_undone(self, event):
        await self.send_json({**event, "type": "draw_undone"})

    async def group_draw_viewer_count(self, event):
        await self.send_json({**event, "type": "viewer_count"})

    async def _handle_set_scene(self, content):
        """Presentation-only scene switch (never alters tournament data or seeding)."""
        allowed = ("waiting", "starting_soon", "opening", "format", "draw", "groups", "fixtures", "bracket", "closing")
        scene = str(content.get("scene") or "waiting").strip().lower()
        if scene not in allowed:
            await self.send_json({"type": "error", "message": f"Invalid ceremony scene: {scene}"})
            return
        paused = bool(content.get("paused", False))
        await self._set_scene_state(scene, paused=paused)
        ceremony = await self._build_ceremony_payload()
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.scene_change",
            "ceremony": ceremony,
        })

    async def group_draw_broadcast_update(self, event):
        await self.send_json({**event, "type": "broadcast_update"})

    async def group_draw_scene_change(self, event):
        await self.send_json({**event, "type": "scene_change"})

    async def _handle_save_pre_draw_schedule(self, content):
        """Persist pre-draw auto-schedule blueprint into tournament.config."""
        raw = content.get("schedule_config")
        if not isinstance(raw, dict):
            await self.send_json({"type": "error", "message": "Invalid schedule configuration."})
            return

        @database_sync_to_async
        def _save():
            from apps.tournaments.models import Tournament
            t = Tournament.objects.get(id=self.tournament_id)
            cfg = dict(t.config or {}) if isinstance(t.config, dict) else {}
            matchdays = raw.get("matchdays")
            if not isinstance(matchdays, list) or not matchdays:
                matchdays = [0, 1, 2, 3, 4, 5, 6]
            cleaned = {
                "enabled": bool(raw.get("enabled", False)),
                "preset": str(raw.get("preset") or "night_cup")[:40],
                "start_time": str(raw.get("start_time") or "")[:40],
                "daily_start": str(raw.get("daily_start") or "21:00")[:8],
                "daily_end": str(raw.get("daily_end") or "00:30")[:8],
                "matches_per_day": max(1, min(64, int(raw.get("matches_per_day") or 8))),
                "max_concurrent": max(1, min(16, int(raw.get("max_concurrent") or 2))),
                "match_duration_minutes": max(5, min(180, int(raw.get("match_duration_minutes") or 20))),
                "break_minutes": max(0, min(120, int(raw.get("break_minutes") or 5))),
                "matchdays": [int(d) for d in matchdays if str(d).isdigit() and 0 <= int(d) <= 6],
                "notify_participants": bool(raw.get("notify_participants", True)),
            }
            cfg["pre_draw_schedule"] = cleaned
            t.config = cfg
            t.save(update_fields=["config"])
            return cleaned

        saved = await _save()
        ceremony = await self._build_ceremony_payload()
        await self.send_json({"type": "pre_draw_schedule_saved", "schedule_config": saved, "ceremony": ceremony})

    async def _handle_save_ceremony_copy(self, content):
        """Persist custom Opening / Closing broadcast slate copy and push live to viewers."""
        raw = content.get("ceremony_copy")
        if not isinstance(raw, dict):
            await self.send_json({"type": "error", "message": "Invalid ceremony copy payload."})
            return

        @database_sync_to_async
        def _save():
            from apps.tournaments.models import Tournament
            t = Tournament.objects.get(id=self.tournament_id)
            cfg = dict(t.config or {}) if isinstance(t.config, dict) else {}
            cleaned = {
                "opening_kicker": str(raw.get("opening_kicker") or "").strip()[:60],
                "opening_title": str(raw.get("opening_title") or "").strip()[:120],
                "opening_subtitle": str(raw.get("opening_subtitle") or "").strip()[:260],
                "closing_kicker": str(raw.get("closing_kicker") or "").strip()[:60],
                "closing_title": str(raw.get("closing_title") or "").strip()[:120],
                "closing_subtitle": str(raw.get("closing_subtitle") or "").strip()[:260],
                "closing_note": str(raw.get("closing_note") or "").strip()[:200],
            }
            cfg["ceremony_copy"] = cleaned
            t.config = cfg
            update_fields = ["config"]
            if "stream_youtube_url" in raw:
                yt = str(raw.get("stream_youtube_url") or "").strip()[:500]
                if yt == "" or yt.startswith(("https://", "http://")):
                    t.stream_youtube_url = yt
                    update_fields.append("stream_youtube_url")
            t.save(update_fields=update_fields)
            return cleaned

        await _save()
        ceremony = await self._build_ceremony_payload()
        await self.channel_layer.group_send(self.group_name, {
            "type": "group_draw.scene_change",
            "ceremony": ceremony,
        })

    async def _get_scene_state(self):
        data = await database_sync_to_async(cache.get)(f"draw_scene:{self.tournament_id}")
        if isinstance(data, dict) and data.get("scene"):
            return {"scene": str(data["scene"]), "paused": bool(data.get("paused", False))}
        return {"scene": "waiting", "paused": False}

    async def _set_scene_state(self, scene, paused=False):
        await database_sync_to_async(cache.set)(
            f"draw_scene:{self.tournament_id}",
            {"scene": scene, "paused": bool(paused)},
            DRAW_SESSION_TTL,
        )

    @database_sync_to_async
    def _build_ceremony_payload(self):
        """Build read-only presentation payload strictly from published DB state."""
        from zoneinfo import ZoneInfo
        from apps.tournaments.models import Bracket, BracketNode, Group, GroupStanding, Match, Registration, Tournament
        from apps.tournaments.services.play_in_stage_service import (
            get_play_in_config,
            get_play_in_group,
            get_primary_groups,
            is_play_in_enabled,
        )

        scene_state = cache.get(f"draw_scene:{self.tournament_id}")
        if not isinstance(scene_state, dict) or not scene_state.get("scene"):
            scene_state = {"scene": "waiting", "paused": False}

        try:
            t = Tournament.objects.select_related("game").get(id=self.tournament_id)
        except Tournament.DoesNotExist:
            return {"scene": scene_state["scene"], "paused": bool(scene_state.get("paused")), "context": {}}

        tz_name = getattr(t, "timezone_name", None) or "Asia/Dhaka"
        try:
            tz = ZoneInfo(tz_name)
        except Exception:
            tz = ZoneInfo("Asia/Dhaka")
            tz_name = "Asia/Dhaka"
        tz_label = "BST (UTC+6)" if tz_name == "Asia/Dhaka" else tz_name

        from apps.tournaments.services.round_naming import is_playoff_cross_group_mode

        confirmed_count = Registration.objects.filter(
            tournament=t, status__in=[Registration.CONFIRMED, Registration.AUTO_APPROVED], is_deleted=False,
        ).count()
        primary_groups = get_primary_groups(t)
        play_in_group = get_play_in_group(t)
        play_in_on = is_play_in_enabled(t)
        pi_cfg = get_play_in_config(t)
        playoff_cg = is_playoff_cross_group_mode(t)

        num_groups = len(primary_groups) if primary_groups else (4 if playoff_cg else (6 if confirmed_count == 18 else max(2, confirmed_count // 4)))
        group_size = primary_groups[0].max_participants if primary_groups else (5 if playoff_cg else (3 if confirmed_count == 18 else max(2, confirmed_count // max(1, num_groups))))
        if playoff_cg:
            direct_per_group = 1
            direct_total = num_groups
            playoff_count = num_groups * 2
            play_in_count = 0
            play_in_adv = 0
            knockout_size = direct_total + playoff_count
            stage1_matches = num_groups * (group_size * (group_size - 1) // 2)
            stage2_matches = 0
            stage3_matches = 11  # 4 Playoff + 4 QF + 2 SF + 1 Grand Final
        else:
            direct_per_group = primary_groups[0].advancement_count if primary_groups else 2
            direct_total = num_groups * direct_per_group
            playoff_count = 0
            play_in_count = num_groups if play_in_on else 0
            play_in_adv = pi_cfg["advancement_count"] if play_in_on else 0
            knockout_size = direct_total + play_in_adv
            stage1_matches = num_groups * (group_size * (group_size - 1) // 2)
            stage2_matches = (play_in_count * (play_in_count - 1) // 2) if play_in_on and play_in_count >= 2 else 0
            stage3_matches = max(0, knockout_size - 1)

        # Published scheduled fixtures (strictly read-only, formatted in tournament local timezone)
        fixtures_qs = (
            Match.objects.filter(tournament=t, is_deleted=False, scheduled_time__isnull=False)
            .exclude(state=Match.CANCELLED)
            .order_by("scheduled_time", "round_number", "match_number")[:60]
        )
        fixtures = []
        for m in fixtures_qs:
            lobby = m.lobby_info or {}
            local_dt = m.scheduled_time.astimezone(tz)
            stage_key = "knockout" if m.bracket_id else (
                "play_in_stage" if (lobby.get("stage_key") == "play_in_stage" or lobby.get("stage_role") == "play_in")
                else "group_stage"
            )
            fixtures.append({
                "match_number": m.match_number,
                "round_number": m.round_number,
                "stage": stage_key,
                "group_name": lobby.get("group_name") or ("Knockout" if m.bracket_id else ""),
                "p1": m.participant1_name or "TBD",
                "p2": m.participant2_name or "TBD",
                "date_key": local_dt.strftime("%Y-%m-%d"),
                "date": local_dt.strftime("%a, %d %b"),
                "time": local_dt.strftime("%I:%M %p"),
                "state": m.state,
            })

        # Stage 2 Second Chance table (only if already published)
        second_chance_rows = []
        if play_in_group:
            for s in GroupStanding.objects.filter(group=play_in_group, is_deleted=False).select_related("user").order_by("rank", "id"):
                pname = s.user.username if s.user else s.participant_name
                if s.user and hasattr(s.user, "profile") and getattr(s.user.profile, "display_name", ""):
                    pname = s.user.profile.display_name
                second_chance_rows.append({
                    "rank": s.rank,
                    "name": pname,
                    "played": s.matches_played,
                    "points": float(s.points or 0),
                    "gd": s.goal_difference,
                    "advancing": s.is_advancing,
                    "eliminated": s.is_eliminated,
                })

        # Stage 3 Knockout rounds (strictly from published BracketNodes; unknown slots remain "TBD")
        ko_rounds = []
        bracket = Bracket.objects.filter(tournament=t).first()
        if bracket:
            bstruct = bracket.bracket_structure or {}
            skip_byes = bool(bstruct.get("skip_byes_in_display"))
            nodes = list(BracketNode.objects.filter(bracket=bracket).order_by("round_number", "match_number_in_round"))
            by_round = {}
            for n in nodes:
                if skip_byes and n.is_bye:
                    continue
                by_round.setdefault(n.round_number, []).append({
                    "match": n.match_number_in_round,
                    "p1": n.participant1_name or "TBD",
                    "p2": n.participant2_name or "TBD",
                    "winner": (n.participant1_name if n.winner_id and n.winner_id == n.participant1_id else (n.participant2_name if n.winner_id and n.winner_id == n.participant2_id else "")),
                })
            for rn in sorted(by_round.keys()):
                ko_rounds.append({
                    "round": rn,
                    "label": bracket.get_round_name(rn) if hasattr(bracket, "get_round_name") else f"Round {rn}",
                    "matches": by_round[rn],
                })

        # Champion / Runner-Up (only if official TournamentResult exists)
        champion_info = None
        try:
            from apps.tournaments.models.result import TournamentResult
            res = TournamentResult.objects.filter(tournament=t, is_deleted=False).select_related("winner__user", "runner_up__user").first()
            if res and res.winner_id:
                def _rname(reg):
                    if not reg:
                        return ""
                    if reg.user:
                        prof = getattr(reg.user, "profile", None)
                        return getattr(prof, "display_name", "") or reg.user.username
                    return f"Entry #{reg.id}"
                champion_info = {
                    "champion": _rname(res.winner),
                    "runner_up": _rname(res.runner_up),
                }
        except Exception:
            pass

        # Projected knockout tree for broadcast Stage & Bracket Reveal before KO is generated
        projected_bracket = []
        if not ko_rounds:
            if playoff_cg:
                projected_bracket = [
                    {
                        "label": "Playoff Round",
                        "subtitle": "2nd & 3rd Cross-Group",
                        "matches": [
                            {"code": "P3", "feeds": "Feeds QF1", "p1": "C2 · Group C #2", "p2": "D3 · Group D #3"},
                            {"code": "P4", "feeds": "Feeds QF2", "p1": "D2 · Group D #2", "p2": "C3 · Group C #3"},
                            {"code": "P1", "feeds": "Feeds QF3", "p1": "A2 · Group A #2", "p2": "B3 · Group B #3"},
                            {"code": "P2", "feeds": "Feeds QF4", "p1": "B2 · Group B #2", "p2": "A3 · Group A #3"},
                        ],
                    },
                    {
                        "label": "Quarter-Finals",
                        "subtitle": "Group #1 Direct + Playoff Winners",
                        "matches": [
                            {"code": "QF1", "feeds": "Direct QF", "p1": "A1 · Group A #1", "p2": "Winner P3"},
                            {"code": "QF2", "feeds": "Direct QF", "p1": "B1 · Group B #1", "p2": "Winner P4"},
                            {"code": "QF3", "feeds": "Direct QF", "p1": "C1 · Group C #1", "p2": "Winner P1"},
                            {"code": "QF4", "feeds": "Direct QF", "p1": "D1 · Group D #1", "p2": "Winner P2"},
                        ],
                    },
                    {
                        "label": "Semi-Finals",
                        "subtitle": "4 Players",
                        "matches": [
                            {"code": "SF1", "feeds": "Finalist 1", "p1": "Winner QF1", "p2": "Winner QF2"},
                            {"code": "SF2", "feeds": "Finalist 2", "p1": "Winner QF3", "p2": "Winner QF4"},
                        ],
                    },
                    {
                        "label": "Grand Final",
                        "subtitle": "Championship",
                        "matches": [
                            {"code": "GF", "feeds": "Trophy", "p1": "Winner SF1", "p2": "Winner SF2"},
                        ],
                    },
                ]
            elif play_in_on:
                projected_bracket = [
                    {
                        "label": "Round of 16",
                        "subtitle": "12 Direct + 4 Second Chance",
                        "matches": [
                            {"code": f"R16-{i}", "feeds": f"QF{(i + 1) // 2}", "p1": f"Seed #{i}", "p2": f"Seed #{17 - i}"}
                            for i in range(1, 9)
                        ],
                    },
                    {
                        "label": "Quarter-Finals",
                        "subtitle": "8 Players",
                        "matches": [{"code": f"QF{i}", "feeds": f"SF{(i + 1) // 2}", "p1": f"Winner R16-{i*2-1}", "p2": f"Winner R16-{i*2}"} for i in range(1, 5)],
                    },
                    {
                        "label": "Semi-Finals",
                        "subtitle": "4 Players",
                        "matches": [
                            {"code": "SF1", "feeds": "Final", "p1": "Winner QF1", "p2": "Winner QF2"},
                            {"code": "SF2", "feeds": "Final", "p1": "Winner QF3", "p2": "Winner QF4"},
                        ],
                    },
                    {
                        "label": "Grand Final",
                        "subtitle": "Championship",
                        "matches": [{"code": "GF", "feeds": "Trophy", "p1": "Winner SF1", "p2": "Winner SF2"}],
                    },
                ]
            elif knockout_size >= 4:
                cur_m = max(2, knockout_size // 2)
                first_matches = [
                    {"code": f"M{i+1}", "feeds": "Next Round", "p1": f"Seed #{i+1}", "p2": f"Seed #{knockout_size - i}"}
                    for i in range(cur_m)
                ]
                r_lbl = "Round of 16" if cur_m == 8 else ("Quarter-Finals" if cur_m == 4 else "Semi-Finals")
                projected_bracket.append({"label": r_lbl, "subtitle": f"{knockout_size} Qualifiers", "matches": first_matches})
                while cur_m > 1:
                    cur_m //= 2
                    lbl = "Grand Final" if cur_m == 1 else ("Semi-Finals" if cur_m == 2 else "Quarter-Finals")
                    projected_bracket.append({
                        "label": lbl,
                        "subtitle": "Championship" if cur_m == 1 else f"{cur_m * 2} Players",
                        "matches": [{"code": f"{lbl[:2].upper()}{j+1}", "feeds": "", "p1": "Winner Prev A", "p2": "Winner Prev B"} for j in range(cur_m)],
                    })

        t_cfg = t.config if isinstance(t.config, dict) else {}
        return {
            "scene": scene_state["scene"],
            "paused": bool(scene_state.get("paused", False)),
            "context": {
                "tournament_name": t.name,
                "current_stage": t.get_current_stage(),
                "timezone": tz_name,
                "timezone_label": tz_label,
                "ceremony_copy": t_cfg.get("ceremony_copy") or {},
                "pre_draw_schedule": t_cfg.get("pre_draw_schedule") or {},
                "stream_youtube_url": (t.stream_youtube_url or "").strip(),
                "draw_starts_at": (t_cfg.get("draw_starts_at") or ""),
                "format": {
                    "total_players": confirmed_count or t.max_participants,
                    "num_groups": num_groups,
                    "group_size": group_size,
                    "direct_per_group": direct_per_group,
                    "direct_total": direct_total,
                    "playoff_cross_group": playoff_cg,
                    "playoff_count": playoff_count,
                    "play_in_enabled": play_in_on,
                    "play_in_name": pi_cfg["name"],
                    "play_in_count": play_in_count,
                    "play_in_advances": play_in_adv,
                    "knockout_size": knockout_size,
                    "total_matches": stage1_matches + stage2_matches + stage3_matches,
                },
                "fixtures": fixtures,
                "second_chance": {
                    "name": play_in_group.name if play_in_group else pi_cfg["name"],
                    "advancement_count": play_in_group.advancement_count if play_in_group else pi_cfg["advancement_count"],
                    "rows": second_chance_rows,
                } if second_chance_rows else None,
                "knockout_rounds": ko_rounds,
                "projected_bracket": projected_bracket,
                "champion": champion_info,
            },
        }

    # ------------------------------------------------------------------ #
    # Fill strategy helpers
    # ------------------------------------------------------------------ #

    def _pick_target_group(self, session, fill_strategy, player=None):
        """Return the next group name to receive a player, or None if all full.

        Supports org_constraint: if set, avoid placing more than N teams from
        the same organization into a single group (best-effort).
        """
        groups = session["groups"]
        assignments = session["assignments"]
        group_size = session["group_size"]
        org_constraint = session.get("org_constraint")

        # Determine player's org for constraint checking
        player_org_id = None
        if player and org_constraint:
            player_org_id = player.get("organization_id")

        def _org_ok(group_name):
            """Check if placing this player's org in group_name violates the constraint."""
            if not player_org_id or not org_constraint:
                return True
            max_per = org_constraint.get("max_per_group", 1)
            count = sum(
                1 for p in assignments.get(group_name, [])
                if p.get("organization_id") == player_org_id
            )
            return count < max_per

        if fill_strategy == "random":
            non_full = [g for g in groups if len(assignments.get(g, [])) < group_size]
            if not non_full:
                return None
            # If pot seeding is active, randomly pick among groups at the lowest fill tier
            # so each pot still lands evenly 1-per-group in unpredictable group order.
            if player and player.get("pot"):
                min_len = min(len(assignments.get(g, [])) for g in non_full)
                candidates = [g for g in non_full if len(assignments.get(g, [])) == min_len]
            else:
                candidates = non_full
            if player_org_id:
                org_safe = [g for g in candidates if _org_ok(g)]
                if org_safe:
                    candidates = org_safe
            return random.choice(candidates)

        if fill_strategy == "sequential":
            # Fill Group A completely, then Group B, etc.
            # First pass: respect org constraint
            if player_org_id:
                for g in groups:
                    if len(assignments.get(g, [])) < group_size and _org_ok(g):
                        return g
            # Fallback: ignore org constraint (best-effort)
            for g in groups:
                if len(assignments.get(g, [])) < group_size:
                    return g
            return None
        else:
            # round_robin: Slot 1 in all groups, then Slot 2, etc.
            idx = session.get("next_group_index", 0)
            if idx < len(groups):
                target = groups[idx]
                if len(assignments.get(target, [])) < group_size:
                    if _org_ok(target):
                        return target
                    # Org conflict: try other groups at the same fill level
                    if player_org_id:
                        target_count = len(assignments.get(target, []))
                        for g in groups:
                            if (len(assignments.get(g, [])) == target_count
                                    and len(assignments.get(g, [])) < group_size
                                    and _org_ok(g)):
                                return g
                    # Best-effort fallback: use the original target anyway
                    return target
            # Fallback: scan ALL groups for any non-full slot
            if player_org_id:
                for g in groups:
                    if len(assignments.get(g, [])) < group_size and _org_ok(g):
                        return g
            for g in groups:
                if len(assignments.get(g, [])) < group_size:
                    return g
            return None

    def _advance_group_index(self, session, fill_strategy):
        """Move the group pointer after an assignment."""
        if fill_strategy in ("sequential", "random"):
            return  # sequential fills first non-full; random picks dynamically each draw
        # round_robin: advance to next group, wrap if needed
        groups = session["groups"]
        assignments = session["assignments"]
        idx = session.get("next_group_index", 0) + 1
        if idx >= len(groups):
            # Check if we need to wrap (next round of slots)
            counts = [len(assignments.get(g, [])) for g in groups]
            if len(set(counts)) <= 1:
                idx = 0  # start new round — all groups equal
            else:
                # Partial round: find first group with the minimum count
                min_count = min(counts)
                for i, g in enumerate(groups):
                    if len(assignments.get(g, [])) == min_count:
                        idx = i
                        break
        session["next_group_index"] = idx

    def _recompute_group_index(self, session, fill_strategy):
        """Recompute next_group_index after an undo or manual op."""
        groups = session["groups"]
        assignments = session["assignments"]
        group_size = session["group_size"]

        if fill_strategy == "sequential":
            session["next_group_index"] = 0
            for i, g in enumerate(groups):
                if len(assignments.get(g, [])) < group_size:
                    session["next_group_index"] = i
                    return
            session["next_group_index"] = len(groups)
        else:
            # Round-robin: find the group with fewest players that should go next
            min_count = min(len(assignments.get(g, [])) for g in groups) if groups else 0
            for i, g in enumerate(groups):
                if len(assignments.get(g, [])) == min_count:
                    session["next_group_index"] = i
                    return
            session["next_group_index"] = 0

    # ------------------------------------------------------------------ #
    # Redis session helpers
    # ------------------------------------------------------------------ #

    async def _notify_hub_draw_state(self):
        try:
            await self.channel_layer.group_send(
                f"tournament_{self.tournament_id}",
                {"type": "tournament_event", "event_type": "draw_state_changed",
                 "tournament_id": self.tournament_id},
            )
        except Exception:
            logger.warning("Could not notify Hub of draw state change", exc_info=True)

    async def _get_session(self):
        return await database_sync_to_async(cache.get)(
            f"draw_session:{self.tournament_id}"
        )

    async def _save_session(self, session):
        await database_sync_to_async(cache.set)(
            f"draw_session:{self.tournament_id}", session, DRAW_SESSION_TTL
        )

    async def _delete_session(self):
        await database_sync_to_async(cache.delete)(
            f"draw_session:{self.tournament_id}"
        )

    def _sanitize_session(self, session):
        """Return a safe copy of session for client consumption."""
        # Include full queue data so spectator/director can build UI
        queue_data = [
            {
                "user_id": p.get("user_id"),
                "registration_id": p.get("registration_id"),
                "name": p.get("name", ""),
                "display_name": p.get("display_name", p.get("name", "")),
                "avatar_url": p.get("avatar_url", ""),
            }
            for p in session.get("queue", [])
        ]
        return {
            "tournament_id": session.get("tournament_id"),
            "groups": session.get("groups", []),
            "advancement": {
                group["name"]: group["advancement_count"] for group in session.get("groups_info", [])
            },
            "group_size": session.get("group_size", 4),
            "assignments": session.get("assignments", {}),
            "drawn_count": session.get("drawn_count", 0),
            "remaining": len(session.get("queue", [])),
            "total": session.get("total", 0),
            "started_at": session.get("started_at"),
            "finalized": session.get("finalized", False),
            "seed_hash": session.get("seed_hash"),
            "total_matches": session.get("total_matches"),
            "fill_strategy": session.get("fill_strategy", "round_robin"),
            "pot_config": session.get("pot_config"),
            "broadcast_config": session.get("broadcast_config"),
            "can_undo": len(session.get("draw_log", [])) > 0,
            "queue": queue_data,
        }

    # ------------------------------------------------------------------ #
    # Viewer count helpers
    # ------------------------------------------------------------------ #

    async def _incr_viewers(self, delta):
        """Increment or decrement the viewer count for this draw."""
        key = f"draw_viewers:{self.tournament_id}"
        try:
            current = await database_sync_to_async(cache.get)(key) or 0
            new_count = max(0, current + delta)
            await database_sync_to_async(cache.set)(key, new_count, DRAW_SESSION_TTL)
        except Exception:
            pass

    async def _broadcast_viewer_count(self):
        """Send current viewer count to all connected clients."""
        key = f"draw_viewers:{self.tournament_id}"
        try:
            count = await database_sync_to_async(cache.get)(key) or 0
            await self.channel_layer.group_send(self.group_name, {
                "type": "group_draw.viewer_count",
                "count": count,
            })
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # Database helpers
    # ------------------------------------------------------------------ #

    @database_sync_to_async
    def _is_organizer(self):
        if not self.user or not self.user.is_authenticated:
            return False
        try:
            from apps.tournaments.models import Tournament
            tournament = Tournament.objects.get(id=self.tournament_id)

            # Direct owner, platform superuser, or staff — always allowed
            if (
                tournament.organizer_id == self.user.id
                or self.user.is_superuser
                or self.user.is_staff
            ):
                return True

            # Staff with manage_brackets capability via TournamentStaffAssignment
            from apps.tournaments.models.staffing import TournamentStaffAssignment
            return TournamentStaffAssignment.objects.filter(
                tournament=tournament,
                user=self.user,
                is_active=True,
                role__capabilities__has_key="manage_brackets",
            ).exists()
        except Exception:
            return False

    @database_sync_to_async
    def _committed_snapshot(self):
        from apps.organizations.models import Team
        from apps.tournaments.models import Match, Registration
        from apps.tournaments.models.group import GroupStage, GroupStanding
        from apps.tournaments.services.group_draw_identity import draw_identity
        rows = list(GroupStanding.objects.filter(
            group__tournament_id=self.tournament_id, group__is_deleted=False, is_deleted=False,
        ).select_related("group", "user", "user__profile").order_by("group__display_order", "id"))
        if not rows:
            return None
        teams = Team.objects.in_bulk({row.team_id for row in rows if row.team_id})
        registrations = {
            ("team", reg.team_id) if reg.team_id else ("user", reg.user_id): reg.pk
            for reg in Registration.objects.filter(
                tournament_id=self.tournament_id, status=Registration.CONFIRMED, is_deleted=False
            )
        }
        assignments = {}
        for row in rows:
            identity = draw_identity(row.user, teams.get(row.team_id))
            key = ("team", row.team_id) if row.team_id else ("user", row.user_id)
            assignments.setdefault(row.group.name.split()[-1], []).append({
                **identity, "user_id": row.user_id or row.team_id,
                "registration_id": registrations.get(key),
            })
        stage = GroupStage.objects.filter(tournament_id=self.tournament_id).first()
        audit = ((stage.config if stage else None) or {}).get("draw_audit", {})
        return {"seed_hash": audit.get("seed_hash"),
                "total_matches": Match.objects.filter(
                    tournament_id=self.tournament_id, bracket__isnull=True, is_deleted=False).count(),
                "groups": list(assignments), "group_size": max(map(len, assignments.values())),
                "advancement": {row.group.name.split()[-1]: row.group.advancement_count for row in rows},
                "assignments": assignments, "queue": [], "drawn_count": len(rows), "total": len(rows),
                "finalized": True}

    @database_sync_to_async
    def _minimum_participants(self):
        from apps.tournaments.models import Tournament
        return Tournament.objects.values_list("min_participants", flat=True).get(id=self.tournament_id)

    @database_sync_to_async
    def _draw_committed(self):
        from apps.tournaments.models.group import GroupStanding
        return GroupStanding.objects.filter(
            group__tournament_id=self.tournament_id, group__is_deleted=False, is_deleted=False,
        ).exists()

    @database_sync_to_async
    def _get_confirmed_participants(self):
        from apps.tournaments.services.group_draw_identity import draw_participants

        return draw_participants(self.tournament_id)

    @database_sync_to_async
    def _get_groups(self):
        """Get configured groups for this tournament."""
        from apps.tournaments.models.group import Group
        groups = Group.objects.filter(
            tournament_id=self.tournament_id,
            is_deleted=False,
        ).order_by("display_order", "name")

        return [
            {
                "id": g.id,
                "name": g.name.split()[-1] if " " in g.name else g.name,
                "full_name": g.name,
                "max_participants": g.max_participants,
                "advancement_count": g.advancement_count,
            }
            for g in groups
        ]

    @database_sync_to_async
    def _ensure_group_architecture(self, num_groups, group_size, advancement_count):
        """Create or update Group objects to match the requested architecture.

        Deletes excess groups, creates missing ones, updates existing.
        Also creates/updates the GroupStage model.
        """
        from apps.tournaments.models.group import Group, GroupStage

        existing = list(Group.objects.filter(
            tournament_id=self.tournament_id, is_deleted=False,
        ).order_by("display_order", "name"))

        letters = [chr(65 + i) for i in range(num_groups)]  # A, B, C, ...

        # Delete excess groups
        if len(existing) > num_groups:
            for g in existing[num_groups:]:
                g.is_deleted = True
                g.deleted_at = timezone.now()
                g.save(update_fields=["is_deleted", "deleted_at"])
            existing = existing[:num_groups]

        # Update existing groups
        for i, g in enumerate(existing):
            g.name = f"Group {letters[i]}"
            g.display_order = i
            g.max_participants = group_size
            g.advancement_count = advancement_count
            g.save(update_fields=["name", "display_order", "max_participants", "advancement_count"])

        # Create missing groups
        for i in range(len(existing), num_groups):
            Group.objects.create(
                tournament_id=self.tournament_id,
                name=f"Group {letters[i]}",
                display_order=i,
                max_participants=group_size,
                advancement_count=advancement_count,
            )

        # Ensure GroupStage record
        gs, created = GroupStage.objects.get_or_create(
            tournament_id=self.tournament_id,
            defaults={
                "num_groups": num_groups,
                "group_size": group_size,
                "advancement_count_per_group": advancement_count,
            },
        )
        if not created:
            gs.num_groups = num_groups
            gs.group_size = group_size
            gs.advancement_count_per_group = advancement_count
            gs.save(update_fields=["num_groups", "group_size", "advancement_count_per_group"])

    @database_sync_to_async
    @transaction.atomic
    def _commit_assignments(self, assignments, groups_info):
        """Commit draw assignments to DB via GroupStageService."""
        from apps.tournaments.models.group import Group, GroupStanding
        from apps.tournaments.models import Tournament

        tournament = Tournament.objects.select_for_update().get(id=self.tournament_id)
        if GroupStanding.objects.filter(group__tournament=tournament, group__is_deleted=False, is_deleted=False).exists():
            raise ValueError("This draw is already finalized.")
        is_team = tournament.participation_type == Tournament.TEAM

        # Build group lookup: letter → Group object
        group_objs = {
            (g.name.split()[-1] if " " in g.name else g.name): g
            for g in Group.objects.filter(
                tournament_id=self.tournament_id, is_deleted=False
            )
        }

        total_assigned = 0
        for group_letter, players in assignments.items():
            group = group_objs.get(group_letter)
            if not group:
                logger.warning("Group %s not found for tournament %s", group_letter, self.tournament_id)
                continue
            for player in players:
                user_id = player.get("user_id")
                reg_id = player.get("registration_id")

                # Determine if this is a team or solo entry
                if is_team:
                    # For teams, user_id holds the team_id from _get_participants
                    exists = GroupStanding.objects.filter(
                        group=group, team_id=user_id, is_deleted=False
                    ).exists()
                    if exists:
                        continue
                    GroupStanding.objects.create(
                        group=group,
                        team_id=user_id,
                        rank=0,
                        matches_played=0,
                        matches_won=0,
                        matches_drawn=0,
                        matches_lost=0,
                        points=0,
                    )
                else:
                    exists = GroupStanding.objects.filter(
                        group=group, user_id=user_id, is_deleted=False
                    ).exists()
                    if exists:
                        continue
                    GroupStanding.objects.create(
                        group=group,
                        user_id=user_id,
                        rank=0,
                        matches_played=0,
                        matches_won=0,
                        matches_drawn=0,
                        matches_lost=0,
                        points=0,
                    )
                total_assigned += 1

        # Try to generate matches via the service
        total_matches = 0
        scheduled_matches = 0
        try:
            from apps.tournaments.api.toc.brackets_service import TOCBracketsService  # same generator as the console
            total_matches = TOCBracketsService.generate_group_matches(tournament, {}, self.user)["generated_matches"]
            pre_sched = (tournament.config or {}).get("pre_draw_schedule") if isinstance(tournament.config, dict) else None
            if total_matches > 0 and isinstance(pre_sched, dict) and pre_sched.get("enabled") and pre_sched.get("start_time"):
                try:
                    from datetime import time as _dt_time

                    def _parse_hhmm(val, fallback_h, fallback_m):
                        if isinstance(val, _dt_time):
                            return val
                        try:
                            return _dt_time.fromisoformat(str(val).strip())
                        except Exception:
                            return _dt_time(fallback_h, fallback_m)

                    sched_res = TOCBracketsService.auto_schedule(tournament, {
                        "start_time": pre_sched.get("start_time"),
                        "daily_start": _parse_hhmm(pre_sched.get("daily_start") or "21:00", 21, 0),
                        "daily_end": _parse_hhmm(pre_sched.get("daily_end") or "00:30", 0, 30),
                        "matches_per_day": int(pre_sched.get("matches_per_day") or 8),
                        "max_concurrent": int(pre_sched.get("max_concurrent") or 2),
                        "match_duration_minutes": int(pre_sched.get("match_duration_minutes") or 20),
                        "break_minutes": int(pre_sched.get("break_minutes") or 5),
                        "matchdays": pre_sched.get("matchdays") or [0, 1, 2, 3, 4, 5, 6],
                        "notify_participants": bool(pre_sched.get("notify_participants", True)),
                    }, self.user)
                    scheduled_matches = int(sched_res.get("scheduled") or 0)
                except Exception as sched_err:
                    logger.warning("Pre-draw auto-schedule skipped after draw finalization: %s", sched_err)
        except Exception as e:
            logger.error("Failed to generate group matches: %s", e)

        # Store audit hash in group stage config
        try:
            from apps.tournaments.models.group import GroupStage
            gs = GroupStage.objects.filter(tournament_id=self.tournament_id).first()
            if gs:
                config = gs.config or {}
                config["draw_audit"] = {
                    "seed_hash": "sha256:" + hashlib.sha256(
                        json.dumps(assignments, sort_keys=True).encode()
                    ).hexdigest(),
                    "drawn_at": timezone.now().isoformat(),
                    "total_assigned": total_assigned,
                }
                gs.config = config
                gs.state = "active"  # the console draw refuses to reshuffle an active stage
                gs.save(update_fields=["config", "state"])
        except Exception as e:
            logger.error("Failed to save draw audit: %s", e)

        # Invalidate TOC caches so returning to TOC after Live Draw immediately shows all groups & fixtures.
        try:
            from apps.tournaments.api.toc.cache_utils import bump_toc_scopes
            bump_toc_scopes(self.tournament_id, 'brackets', 'matches', 'standings', 'overview', 'analytics')
        except Exception as e:
            logger.warning("Failed to bump TOC caches after draw finalization: %s", e)

        return {"total_assigned": total_assigned, "total_matches": total_matches, "scheduled_matches": scheduled_matches}
