"""Recompute group ranks for one tournament with the current tiebreak order.

Dry run by default: ranks are recomputed inside a transaction that is rolled back, and the
changes are printed. Match results, brackets and stages are never touched; --apply writes only
the standings (rank, advancing/eliminated flags, unresolved-tie notes).
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.tournaments.models import GroupStage, GroupStanding, Tournament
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

        def ranks():
            rows = GroupStanding.objects.filter(group__tournament=tournament, is_deleted=False)
            return {s.id: (s.group.name, s.rank, s.is_advancing) for s in rows.select_related("group")}

        before = ranks()
        with transaction.atomic():
            GroupStageService.calculate_group_standings(stage.id)
            after = ranks()
            names = {s.id: str(s.team_id or s.user.username) for s in GroupStanding.objects.filter(
                group__tournament=tournament, is_deleted=False).select_related("user")}
            if not apply:
                transaction.set_rollback(True)
        changed = [(i, before[i], after[i]) for i in after if before.get(i) != after[i]]
        for i, old, new in sorted(changed, key=lambda c: (c[2][0], c[2][1])):
            self.stdout.write(f"{new[0]}: {names[i]} rank {old[1]} -> {new[1]} (advancing {old[2]} -> {new[2]})")
        self.stdout.write(self.style.SUCCESS(
            f"{len(changed)} row(s) {'updated' if apply else 'would change (dry run, nothing written)'}"))
