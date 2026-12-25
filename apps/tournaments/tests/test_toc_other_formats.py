"""TOC on Swiss and double elimination events (TCR-10): standings and schedule order."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.games.models import Game
from apps.tournaments.api.toc.brackets_service import TOCBracketsService
from apps.tournaments.api.toc.standings_service import TOCStandingsService
from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.services.bracket_service import BracketService
from apps.tournaments.services.format_strategy import get_strategy


def _event(fmt, slug):
    User = get_user_model()
    game, _ = Game.objects.get_or_create(slug='efootball', defaults={'name': 'eFootball', 'display_name': 'eFootball',
                                                                     'short_code': 'EFB', 'category': 'SPORTS'})
    org = User.objects.create_user(username=f'org_{slug}', email=f'org_{slug}@example.com', password='test-pass-123')
    now = timezone.now()
    t = Tournament.objects.create(
        name=slug, slug=slug, game=game, organizer=org, format=fmt, participation_type=Tournament.SOLO,
        max_participants=16, min_participants=2, status=Tournament.LIVE, registration_start=now - timedelta(days=5),
        registration_end=now - timedelta(days=1), tournament_start=now)
    for i in range(1, 9):
        u = User.objects.create_user(username=f'p{i}_{slug}', email=f'p{i}_{slug}@example.com', password='test-pass-123')
        Registration.objects.create(tournament=t, user=u, status=Registration.CONFIRMED)
    get_strategy(fmt).generate_fixtures(t, {})
    for m in Match.objects.filter(tournament=t, round_number=1, is_deleted=False, participant1_id__isnull=False,
                                  participant2_id__isnull=False).order_by('match_number')[:4]:
        m.participant1_score, m.participant2_score = 2, 1
        m.winner_id, m.loser_id = m.participant1_id, m.participant2_id
        m.state, m.completed_at = Match.COMPLETED, timezone.now()
        m.save()
        if m.bracket_id:
            BracketService.update_bracket_after_match(m)
    return t


@pytest.mark.django_db
def test_swiss_standings_show_the_swiss_table():
    t = _event('swiss', 'fmt-swiss')
    data = TOCStandingsService.get_standings(t)
    table = data['groups'][0]['standings']
    assert len(table) == 8 and data['summary']['completed_matches'] == 4
    assert [r['wins'] for r in table] == [1, 1, 1, 1, 0, 0, 0, 0]
    assert table[0]['points'] == 1 and data['summary']['leader'] == table[0]['name']


@pytest.mark.django_db
def test_double_elimination_schedule_lists_upper_before_lower_and_next_is_unplayed():
    t = _event('double_elimination', 'fmt-de')
    phases = TOCBracketsService.get_schedule(t)['phases']
    labels = [p['label'] for p in phases]
    first_lower = next(i for i, l in enumerate(labels) if l.lower().startswith('lb'))
    assert phases[0]['status'] == 'done' and not labels[0].lower().startswith('lb')
    assert all(not l.lower().startswith('lb') for l in labels[:first_lower])
    assert phases[first_lower]['status'] == 'current'


@pytest.mark.django_db
def test_deleting_all_battle_royale_matches_deletes_the_lobbies():
    t = _event('battle_royale', 'fmt-br')
    lobbies = Match.objects.filter(tournament=t, is_deleted=False)
    assert lobbies.count() == 4
    TOCBracketsService.reset_bracket(t, t.organizer)
    assert not lobbies.exists()
    get_strategy('battle_royale').generate_fixtures(t, {})  # and they can be made again
    assert lobbies.count() == 4
