"""Planned kick-off times for knockout slots whose match does not exist yet.

Next-round matches are only created once both feeders are decided, so organizers could not
schedule the Quarter-finals, Semi-finals or Final ahead of time. The TOC Schedule keeps a
planned time per bracket node in ``tournament.config['knockout_plan']`` (no migration) and the
bracket applies it when it creates the match.
"""
import logging

from django.utils import timezone
from django.utils.dateparse import parse_datetime

logger = logging.getLogger(__name__)
KEY = 'knockout_plan'
THIRD = 'third'  # the third-place match has no bracket node until both Semi-finals finish


def planned_times(tournament):
    """{node_id: aware datetime} for slots with a planned kick-off."""
    out = {}
    for node_id, iso in ((tournament.config or {}).get(KEY) or {}).items():
        when = parse_datetime(str(iso or ''))
        if when is not None and str(node_id).isdigit():
            out[int(node_id)] = when if timezone.is_aware(when) else timezone.make_aware(when)
    return out


def planned_third(tournament):
    """Planned kick-off of the third-place match, or None."""
    when = parse_datetime(str(((tournament.config or {}).get(KEY) or {}).get(THIRD) or ''))
    if when is None:
        return None
    return when if timezone.is_aware(when) else timezone.make_aware(when)


def save_planned(tournament, changes):
    """Apply {node_id: datetime or None} to the stored plan (None clears a slot)."""
    config = dict(tournament.config or {})
    plan = dict(config.get(KEY) or {})
    for node_id, when in changes.items():
        if when is None:
            plan.pop(str(node_id), None)
        else:
            plan[str(node_id)] = when.isoformat()
    config[KEY] = plan
    tournament.config = config
    tournament.save(update_fields=['config'])


def apply_to_new_match(match, node):
    """Give a freshly created knockout match its planned kick-off, then drop the plan entry
    (from here on the match owns its time). Returns True when a time was applied."""
    from apps.tournaments.models import Tournament
    tournament = Tournament.objects.get(pk=match.tournament_id)  # fresh config, so the save below loses nothing
    when = planned_times(tournament).get(node.id)
    if when is None or match.scheduled_time:
        return False
    from apps.tournaments.services.match_lobby_service import hydrate_match_lobby_info
    match.scheduled_time = when
    match.lobby_info, _ = hydrate_match_lobby_info(match, create_if_missing=True, reset_reminder_marks=True)
    match.save(update_fields=['scheduled_time', 'lobby_info'])
    try:
        save_planned(tournament, {node.id: None})
    except Exception:  # the match already has its time; a stale plan entry is harmless
        logger.exception('could not clear knockout plan entry for node %s', node.id)
    return True
