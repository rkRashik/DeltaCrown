"""Recompute group ranks for one tournament with the current tiebreak order.

Dry run by default: ranks are recomputed inside a transaction that is rolled back, and the
changes are printed. Match results, brackets and stages are never touched; --apply writes only
the standings (rank, advancing/eliminated flags, unresolved-tie notes).
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.tournaments.models import Group, GroupStage, GroupStanding, Tournament
from apps.tournaments.services.group_stage_service import GroupStageService


class Command(BaseCommand):
    help = "Recompute group standings ranks for a tournament (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--tournament-id", type=int, required=True)
        parser.add_argument("--apply", action="store_true", help="Write the new ranks.")

    def handle(self, *args, tournament_id, apply, **options):
        try:
            tournament = Tournament.objects.get(id=tournament_id)
        except Tournament.DoesNotExist:
            raise CommandError(f"Tournament {tournament_id} not found")
        stage = GroupStage.objects.filter(tournament=tournament).order_by("-created_at").first()
        if not stage:
            raise CommandError("This tournament has no group stage")

        def state():
            rows = GroupStanding.objects.filter(group__tournament=tournament, is_deleted=False).select_related("group", "user")
            standings = {
                s.id: {
                    "group": s.group.name, "who": f"team {s.team_id}" if s.team_id else s.user.username,
                    "rank": s.rank, "advancing": s.is_advancing, "eliminated": s.is_eliminated,
                } for s in rows
            }
            ties = {g.name: (g.config or {}).get("unresolved_ties") or [] for g in Group.objects.filter(
                tournament=tournament, is_deleted=False)}
            return standings, ties

        before, ties_before = state()
        with transaction.atomic():
            GroupStageService.calculate_group_standings(stage.id)
            after, ties_after = state()
            if not apply:
                transaction.set_rollback(True)
        changed = [(i, before.get(i), after[i]) for i in after if before.get(i) != after[i]]
        for i, old, new in sorted(changed, key=lambda c: (c[2]["group"], c[2]["rank"])):
            old = old or {}
            self.stdout.write(
                f"{new['group']}: {new['who']} rank {old.get('rank')} -> {new['rank']}, "
                f"advancing {old.get('advancing')} -> {new['advancing']}, "
                f"eliminated {old.get('eliminated')} -> {new['eliminated']}")
        for name in sorted(ties_after):
            if ties_before.get(name) != ties_after[name]:
                self.stdout.write(f"{name}: unresolved ties {len(ties_before.get(name) or [])} -> {len(ties_after[name])}")
        self.stdout.write(self.style.SUCCESS(
            f"{len(changed)} row(s) {'updated' if apply else 'would change (dry run, nothing written)'}"))
