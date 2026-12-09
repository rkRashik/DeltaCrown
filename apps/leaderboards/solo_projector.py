"""Canonical player statistics for solo matches (CL-03).

One ``UserMatchHistory`` row per player per finished match, and ``UserStats`` recomputed from those rows, so
the numbers are the same however many times a match is saved, corrected or reset. The older
``match.completed`` handler could not do this: it subscribed to an event bus nothing publishes to, read
participants as objects, and incremented counters (a corrected result would count twice).

Solo matches store the player's user id in ``participant1_id`` / ``participant2_id`` (team matches store
team ids and keep their own ranking path).
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

DONE = ('completed', 'forfeit')


def _players(match):
    """Entry id -> the user ids behind it: one player in Solo, captain and partner in Duo."""
    from django.contrib.auth import get_user_model
    from apps.tournaments.services.duo_service import side_players
    sides = {i: side_players(match.tournament, i) for i in (match.participant1_id, match.participant2_id) if i}
    known = set(get_user_model().objects.filter(id__in={u for ids in sides.values() for u in ids}).values_list('id', flat=True))
    return {entry: [u for u in ids if u in known] for entry, ids in sides.items()}


def project_match(match) -> None:
    """Make history and stats agree with the match as it is now (idempotent)."""
    from apps.leaderboards.models import UserMatchHistory

    tournament = match.tournament
    if tournament.participation_type != 'solo':
        return
    game_slug = getattr(tournament.game, 'slug', '') or ''
    existing = list(UserMatchHistory.objects.filter(match=match))
    affected = {(h.user_id, h.game_slug) for h in existing}

    finished = match.state in DONE and match.winner_id and match.participant1_id and match.participant2_id
    if not finished:
        if existing:  # reset or cancelled after it had counted
            UserMatchHistory.objects.filter(match=match).delete()
            _recompute(affected)
        return

    players = _players(match)
    sides = ((match.participant1_id, match.participant2_id, match.participant2_name,
              match.participant1_score, match.participant2_score),
             (match.participant2_id, match.participant1_id, match.participant1_name,
              match.participant2_score, match.participant1_score))
    when = match.completed_at or match.updated_at or timezone.now()
    keep = set()
    for me, other, other_name, mine, theirs in sides:
        for player in players.get(me, []):
            keep.add(player)
            affected.add((player, game_slug))
            UserMatchHistory.objects.update_or_create(
                match=match, user_id=player,
                defaults=dict(
                    tournament=tournament, game_slug=game_slug, is_winner=match.winner_id == me, is_draw=False,
                    opponent_user_id=other, opponent_name=(other_name or '')[:255],
                    score_summary=f'{mine}-{theirs}', is_forfeit=match.state == 'forfeit', completed_at=when,
                ),
            )
    UserMatchHistory.objects.filter(match=match).exclude(user_id__in=keep).delete()
    _recompute(affected)


def _recompute(pairs) -> None:
    from apps.leaderboards.models import UserMatchHistory, UserStats

    for user_id, game_slug in sorted(pairs):
        rows = UserMatchHistory.objects.filter(user_id=user_id, game_slug=game_slug)
        agg = rows.aggregate(
            played=Count('id'), won=Count('id', filter=Q(is_winner=True)), drawn=Count('id', filter=Q(is_draw=True)),
            tournaments=Count('tournament', distinct=True), kills=Sum('kills'), deaths=Sum('deaths'),
        )
        played, won, drawn = agg['played'], agg['won'], agg['drawn']
        if not played:
            UserStats.objects.filter(user_id=user_id, game_slug=game_slug).update(
                matches_played=0, matches_won=0, matches_lost=0, matches_drawn=0, win_rate=0, last_match_at=None)
            continue
        last = rows.order_by('-completed_at').values_list('completed_at', flat=True).first()
        stats, _ = UserStats.objects.get_or_create(user_id=user_id, game_slug=game_slug)
        stats.matches_played, stats.matches_won, stats.matches_drawn = played, won, drawn
        stats.matches_lost = played - won - drawn
        stats.tournaments_played = agg['tournaments']
        stats.total_kills, stats.total_deaths = agg['kills'] or 0, agg['deaths'] or 0
        stats.win_rate = (Decimal(won) * 100 / Decimal(played)).quantize(Decimal('0.01'))
        stats.calculate_kd_ratio()
        stats.last_match_at = last
        stats.save()


def on_match_saved(sender, instance, **kwargs) -> None:
    """post_save receiver: project after the surrounding transaction commits."""
    from apps.leaderboards.models import UserMatchHistory
    if instance.state not in DONE and not UserMatchHistory.objects.filter(match_id=instance.pk).exists():
        return  # nothing counted yet, nothing to undo
    transaction.on_commit(lambda: _safe_project(instance.pk))


def _safe_project(match_id) -> None:
    import logging
    from apps.tournaments.models import Match
    try:
        match = Match.objects.select_related('tournament', 'tournament__game').filter(pk=match_id).first()
        if match:
            project_match(match)
    except Exception:  # a stats problem must never break result entry
        logging.getLogger(__name__).exception('Player stats projection failed for match %s', match_id)
