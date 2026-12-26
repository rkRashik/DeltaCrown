"""
TOC Sprint 10 — RBAC Service
========================================
S10-B1  Staff role assignment (uses existing TournamentStaffAssignment)
S10-B2  Permission checker overlay (enhances TOCBaseView)
"""

class TOCRBACService:
    """Event staff and their roles."""

    def __init__(self, tournament):
        self.tournament = tournament

    # ------------------------------------------------------------------
    # S10-B1  Staff role management
    # ------------------------------------------------------------------
    def list_staff(self):
        from apps.tournaments.models import TournamentStaffAssignment

        # ── Organizer (permanent owner row) ──────────────────────────
        organizer = self.tournament.organizer
        owner_entry = {
            "id": None,                # not a TournamentStaffAssignment – can't be deleted
            "user_id": organizer.id,
            "username": organizer.username,
            "display_name": getattr(organizer, "display_name", organizer.username),
            "role_id": None,
            "role_name": "OWNER",
            "is_owner": True,
            "assigned_at": None,
        }

        # ── Assigned staff ───────────────────────────────────────────
        qs = TournamentStaffAssignment.objects.filter(
            tournament=self.tournament
        ).select_related("user", "role").order_by("role__name", "user__username")

        staff = [owner_entry] + [
            {
                "id": s.pk,
                "user_id": s.user_id,
                "username": getattr(s.user, "username", ""),
                "display_name": getattr(s.user, "display_name", getattr(s.user, "username", "")),
                "role_id": s.role_id,
                "role_name": getattr(s.role, "name", ""),
                "is_owner": False,
                "assigned_at": str(s.assigned_at) if hasattr(s, "assigned_at") else None,
            }
            for s in qs
        ]
        return staff

    def assign_staff(self, user_id, role_id):
        from apps.tournaments.models import TournamentStaffAssignment

        obj, created = TournamentStaffAssignment.objects.get_or_create(
            tournament=self.tournament,
            user_id=user_id,
            defaults={"role_id": role_id},
        )
        if not created and (obj.role_id != role_id or not obj.is_active):
            obj.role_id, obj.is_active = role_id, True
            obj.save(update_fields=["role_id", "is_active"])
        return {"id": obj.pk, "user_id": user_id, "role_id": role_id, "created": created}

    def remove_staff(self, assignment_id):
        from apps.tournaments.models import TournamentStaffAssignment

        TournamentStaffAssignment.objects.filter(
            pk=assignment_id, tournament=self.tournament
        ).delete()

    def list_roles(self):
        from apps.tournaments.models import StaffRole

        return list(
            StaffRole.objects.all().order_by("name").values(
                "id", "name", "code", "description", "capabilities",
                "is_referee_role",
            )
        )

    # ------------------------------------------------------------------
    # S10-B2  Permission checker (capability-based)
    # ------------------------------------------------------------------

    # Maps capability flags -> which TOC tabs they unlock
    CAPABILITY_TAB_MAP = {
        "full_access": "*",
        "edit_settings": ["settings", "public-hub-config", "rules", "streams", "clips", "fan-predictions",
                          "prizes", "results-achievements", "match-stats", "analytics"],
        "manage_registrations": ["participants", "checkin", "rosters"],
        "approve_payments": ["payments"],
        "manage_brackets": ["brackets", "matches", "schedule", "standings", "lobby", "checkin"],
        "can_referee_matches": ["matches"],
        "resolve_disputes": ["disputes", "matches"],
        "make_announcements": ["announcements", "notifications", "streams"],
        "manage_media": ["clips", "streams"],
        "view_all": ["overview"],
    }

    def get_user_permissions(self, user):
        """Return tabs, capabilities, and actions this user can access."""
        # Superuser / staff / organizer = full access
        if user.is_superuser:
            return {
                "tabs": "*",
                "capabilities": ["full_access"],
                "is_organizer": True,
            }
        if self.tournament.organizer_id == user.id:
            return {
                "tabs": "*",
                "capabilities": ["full_access"],
                "is_organizer": True,
            }

        from apps.tournaments.models import TournamentStaffAssignment

        assignments = TournamentStaffAssignment.objects.filter(
            tournament=self.tournament, user=user, is_active=True
        ).select_related("role")

        if not assignments.exists():
            return {"tabs": [], "capabilities": ["view_all"], "is_organizer": False}

        # Merge capabilities from all assigned roles
        merged_caps = set()
        for a in assignments:
            caps = getattr(a.role, "capabilities", {}) or {}
            for cap_name, enabled in caps.items():
                if enabled:
                    merged_caps.add(cap_name)

        # Full access shortcut
        if "full_access" in merged_caps:
            return {
                "tabs": "*",
                "capabilities": sorted(merged_caps),
                "is_organizer": False,
            }

        # Resolve tabs from capabilities
        tabs = {"overview"}
        for cap in merged_caps:
            allowed = self.CAPABILITY_TAB_MAP.get(cap, [])
            if allowed == "*":
                return {
                    "tabs": "*",
                    "capabilities": sorted(merged_caps),
                    "is_organizer": False,
                }
            tabs.update(allowed)

        return {
            "tabs": sorted(tabs),
            "capabilities": sorted(merged_caps),
            "is_organizer": False,
        }
