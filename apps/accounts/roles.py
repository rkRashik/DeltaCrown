"""Staff roles for OwnLobby Control.

Each role is a Django group whose permissions decide which Control sections and
actions a staff member gets. Super admins (``is_superuser``) see everything and
are the only ones who can open the raw Database.
"""
from __future__ import annotations

from typing import Dict, Iterable, Tuple

# (app_label, model_name, actions)
PermissionSpec = Tuple[str, str, Tuple[str, ...]]
StaffGroupMap = Dict[str, Iterable[PermissionSpec]]

STAFF_GROUP_DEFINITIONS: StaffGroupMap = {
    "Tournament organizer": (
        ("tournaments", "tournament", ("view", "change", "add")),
        ("tournaments", "registration", ("view", "change", "add")),
        ("tournaments", "match", ("view", "change")),
        ("tournaments", "payment", ("view", "change")),
        ("tournaments", "disputerecord", ("view", "change")),
        ("accounts", "user", ("view", "add")),
        ("user_profile", "gameprofile", ("view",)),
    ),
    "Support": (
        ("tournaments", "tournament", ("view",)),
        ("tournaments", "registration", ("view", "change")),
        ("tournaments", "payment", ("view", "change")),
        ("tournaments", "match", ("view",)),
        ("accounts", "user", ("view",)),
        ("accounts", "accountdeletionrequest", ("view",)),
        ("organizations", "team", ("view",)),
        ("organizations", "organization", ("view",)),
        ("user_profile", "gameprofile", ("view", "change")),
    ),
    "Moderator": (
        ("accounts", "user", ("view", "change")),
        ("organizations", "team", ("view", "change")),
        ("organizations", "organization", ("view", "change")),
        ("user_profile", "gameprofile", ("view", "change")),
        ("moderation", "abusereport", ("view", "change")),
        ("moderation", "moderationsanction", ("view", "change")),
        ("tournaments", "disputerecord", ("view", "change")),
        ("tournaments", "match", ("view",)),
    ),
    "Finance": (
        ("tournaments", "payment", ("view", "change")),
        ("tournaments", "registration", ("view",)),
        ("tournaments", "tournament", ("view",)),
        ("user_profile", "verificationrecord", ("view", "change")),
        ("accounts", "user", ("view",)),
    ),
}

ROLE_SUMMARIES = {
    "Tournament organizer": "Creates tournaments, approves sign-ups and payments, adds players, handles disputes.",
    "Support": "Answers players: checks sign-ups and payments, looks up accounts, teams and game IDs.",
    "Moderator": "Keeps the community safe: reports, sanctions, disputes, game IDs, can turn accounts off.",
    "Finance": "Checks entry fees and the ID players send to claim prizes.",
}

# Role names used before Control; members keep staff access until a super admin moves them to a new role.
LEGACY_GROUP_NAMES = frozenset({"Valorant Organizer", "eFootball Organizer", "Team Moderator", "Support Staff"})

STAFF_GROUP_NAMES = frozenset(STAFF_GROUP_DEFINITIONS.keys()) | LEGACY_GROUP_NAMES


def ensure_staff_roles():
    """Create the role groups and set their permissions from the definitions above. Safe to run often."""
    from django.contrib.auth.models import Group, Permission
    from django.db.models import Q

    groups = {}
    for name, specs in STAFF_GROUP_DEFINITIONS.items():
        query = Q(pk__in=[])
        for app_label, model, actions in specs:
            query |= Q(content_type__app_label=app_label, codename__in=[f"{a}_{model}" for a in actions])
        group, _ = Group.objects.get_or_create(name=name)
        wanted = set(Permission.objects.filter(query).values_list("pk", flat=True))
        if set(group.permissions.values_list("pk", flat=True)) != wanted:
            group.permissions.set(wanted)
        groups[name] = group
    return groups
