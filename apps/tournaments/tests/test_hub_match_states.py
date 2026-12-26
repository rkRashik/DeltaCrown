"""Hub command center: one persisted-state-derived answer per participant situation.

The hub must never invent an opponent or say "nothing to do" while a real action exists.
"""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.tournaments.models import Bracket, Game, Match, Registration, Tournament
from apps.tournaments.views.hub import (
    _build_hub_lifecycle_pipeline,
    _get_next_phase_event,
    _resolve_hub_command_center,
)

User = get_user_model()
pytestmark = pytest.mark.django_db


@pytest.fixture
def arena():
    """A single-elimination event with one registered player and a bracket."""
    now = timezone.now()
    organizer = User.objects.create_user(username='hs-org', email='hs-org@example.test', password=None)
    me = User.objects.create_user(username='hs-me', email='hs-me@example.test', password=None)
    rival = User.objects.create_user(username='hs-rival', email='hs-rival@example.test', password=None)
    game = Game.objects.create(name='Hub State Game', slug='hub-state-game', is_active=True)

    def build(status=Tournament.LIVE):
        tournament = Tournament.objects.create(
            name='Hub State Cup', slug='hub-state-cup', organizer=organizer, game=game,
            format=Tournament.SINGLE_ELIM, participation_type=Tournament.SOLO, max_participants=8,
            min_participants=2, registration_start=now - timedelta(days=2),
            registration_end=now - timedelta(days=1), tournament_start=now + timedelta(hours=20),
            tournament_end=now + timedelta(days=2), status=status)
        registration = Registration.objects.create(
            tournament=tournament, user=me, status=Registration.CONFIRMED, registration_data={})
        bracket = Bracket.objects.create(
            tournament=tournament, format=Bracket.SINGLE_ELIMINATION, total_rounds=2, total_matches=3)
        return tournament, registration, bracket

    def match(tournament, bracket, *, state, rival_known=True, scheduled=True, **extra):
        return Match.objects.create(
            tournament=tournament, bracket=bracket, round_number=1, match_number=1,
            participant1_id=me.id, participant1_name='Me',
            participant2_id=rival.id if rival_known else None,
            participant2_name='Rival' if rival_known else '',
            scheduled_time=now + timedelta(hours=20) if scheduled else None, state=state, **extra)

    return build, match, me, now


def resolve(tournament, registration, me, now):
    return _resolve_hub_command_center(tournament, registration, me, now=now)


def test_no_matches_yet_is_an_honest_waiting_state(arena):
    build, _, me, now = arena
    tournament, registration, _ = build(Tournament.REGISTRATION_CLOSED)

    payload = resolve(tournament, registration, me, now)

    assert payload['state_key'] == 'no_match'
    assert payload['show'] is False


def test_scheduled_match_without_opponent_never_invents_one(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    match(tournament, bracket, state=Match.SCHEDULED, rival_known=False)

    payload = resolve(tournament, registration, me, now)

    assert payload['state_key'] == 'opponent_pending'
    assert payload['opponent_known'] is False
    assert payload['title'] == 'Opponent not decided yet'
    assert 'Opponent' not in payload['title'].replace('Opponent not decided yet', '')
    assert payload['countdown_target']  # the persisted start time is real, so the countdown stays


def test_scheduled_match_with_opponent_names_them(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    match(tournament, bracket, state=Match.SCHEDULED)

    payload = resolve(tournament, registration, me, now)

    assert payload['state_key'] == 'scheduled'
    assert payload['opponent_known'] is True
    assert payload['title'] == 'You vs Rival'


def test_check_in_required_is_an_action(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    match(tournament, bracket, state=Match.CHECK_IN)

    payload = resolve(tournament, registration, me, now)

    assert payload['state_key'] == 'check_in'
    assert payload['cta_action'] == 'check_in'


def test_ready_match_opens_the_match_room(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    ready = match(tournament, bracket, state=Match.READY)

    payload = resolve(tournament, registration, me, now)

    assert payload['state_key'] == 'ready'
    assert payload['cta_action'] == 'enter_lobby'
    assert str(ready.id) in payload['cta_url']


def test_submitted_result_awaiting_confirmation_is_not_called_match_ready(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    match(tournament, bracket, state=Match.PENDING_RESULT)

    payload = resolve(tournament, registration, me, now)

    assert payload['state_key'] == 'result_pending'
    assert payload['title'] == 'Result waiting for confirmation'


def test_disputed_result_is_explained_and_points_to_support(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    match(tournament, bracket, state=Match.DISPUTED, completed_at=now - timedelta(minutes=5))

    payload = resolve(tournament, registration, me, now)

    assert payload['state_key'] == 'disputed'
    assert payload['show'] is True
    assert payload['cta_action'] == 'open_support'


def test_lost_match_is_eliminated(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    rival_id = User.objects.get(username='hs-rival').id
    match(tournament, bracket, state=Match.COMPLETED, winner_id=rival_id, loser_id=me.id,
          completed_at=now - timedelta(minutes=5))

    payload = resolve(tournament, registration, me, now)

    assert payload['state_key'] == 'eliminated'


@pytest.mark.parametrize('format', [Tournament.ROUND_ROBIN, Tournament.SWISS, Tournament.DOUBLE_ELIM])
def test_fixture_loss_without_a_drawn_next_fixture_is_not_elimination(arena, format):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    Tournament.objects.filter(pk=tournament.pk).update(format=format)
    tournament.format = format
    rival_id = User.objects.get(username='hs-rival').id
    match(tournament, bracket, state=Match.COMPLETED, winner_id=rival_id, loser_id=me.id, completed_at=now)

    payload = resolve(tournament, registration, me, now)
    assert payload['state_key'] != 'eliminated'


def test_closed_and_completed_events_ignore_stale_registration_deadline(arena):
    build, _, _, now = arena
    tournament, _, _ = build(Tournament.REGISTRATION_CLOSED)
    tournament.registration_end = now + timedelta(minutes=10)
    assert _get_next_phase_event(tournament, None, now)['label'] == 'Tournament Starts'
    tournament.status = Tournament.COMPLETED
    assert _get_next_phase_event(tournament, None, now)['target'] is None


def test_waitlist_does_not_resolve_an_existing_match_as_a_player_action(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    match(tournament, bracket, state=Match.READY)
    registration.status = Registration.WAITLISTED

    payload = resolve(tournament, registration, me, now)
    assert payload['show'] is False
    assert payload['match_id'] is None


def test_auto_approved_entry_can_check_in_before_the_draw(arena, client):
    from django.urls import reverse

    build, _, me, now = arena
    tournament, registration, _ = build(Tournament.REGISTRATION_CLOSED)
    Tournament.objects.filter(pk=tournament.pk).update(
        tournament_start=now + timedelta(minutes=20),
        enable_check_in=True,
        check_in_minutes_before=60,
    )
    Registration.objects.filter(pk=registration.pk).update(status=Registration.AUTO_APPROVED)
    client.force_login(me)
    action = reverse('tournaments:hub_checkin_api', kwargs={'slug': tournament.slug})

    assert client.post(action).json()['success']
    registration.refresh_from_db()
    assert registration.checked_in


def test_progress_does_not_say_playing_before_the_event_is_live(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build(Tournament.REGISTRATION_CLOSED)
    match(tournament, bracket, state=Match.SCHEDULED)
    command = resolve(tournament, registration, me, now)
    assert command['show'] is True

    pipeline = _build_hub_lifecycle_pipeline(tournament, command_center=command)

    assert pipeline['active_key'] == 'scheduled'


def test_solo_matches_api_finds_matches_stored_by_registration_id(arena, client):
    """Solo matches reference the registration id, which is not the user id."""
    from django.urls import reverse

    build, match, me, now = arena
    tournament, registration, bracket = build()
    Registration.objects.filter(pk=registration.pk).update(id=registration.id + 1000)
    registration = Registration.objects.get(tournament=tournament, user=me)
    assert registration.id != me.id
    Match.objects.create(
        tournament=tournament, bracket=bracket, round_number=1, match_number=1,
        participant1_id=registration.id, participant1_name='Me',
        participant2_id=None, participant2_name='',
        scheduled_time=now + timedelta(hours=20), state=Match.SCHEDULED)

    client.force_login(me)
    data = client.get(reverse('tournaments:hub_matches_api', kwargs={'slug': tournament.slug})).json()

    assert [m['is_my_match'] for m in data['active_matches']] == [True]


@pytest.mark.parametrize('fmt, shown, hidden', [
    (Tournament.BATTLE_ROYALE, ['Lobbies', 'Table'], ['Bracket', 'Fixtures', 'My matches']),
    (Tournament.SINGLE_ELIM, ['My matches', 'Bracket'], ['Standings', 'Lobbies']),
    (Tournament.ROUND_ROBIN, ['Fixtures', 'Standings'], ['Bracket', 'Lobbies']),
])
def test_hub_navigation_uses_the_competition_format_vocabulary(arena, fmt, shown, hidden):
    from django.template.loader import render_to_string

    build, _, me, now = arena
    tournament, _, _ = build()
    tournament.format = fmt

    html = render_to_string('tournaments/hub/_sidebar.html', {'tournament': tournament, 'effective_status': 'live'})

    for label in shown:
        assert f'>{label}<' in html
    for label in hidden:
        assert f'>{label}<' not in html


def test_bracket_api_does_not_call_a_first_round_the_final(arena, client):
    """A 4-player draw whose later rounds are not created yet shows Semifinal then a TBD Final, never "Final" for round 1."""
    from django.urls import reverse
    build, _, me, now = arena
    tournament, _registration, _bracket = build()
    Bracket.objects.filter(tournament=tournament).delete()  # the organizer flow persists matches without a Bracket row
    others = [User.objects.create_user(username=f'bl{i}', email=f'bl{i}@example.test', password=None) for i in range(3)]
    field = [me] + others
    for number, (a, b) in enumerate([(field[0], field[1]), (field[2], field[3])], start=1):
        Match.objects.create(tournament=tournament, round_number=1, match_number=number, state=Match.SCHEDULED,
                             participant1_id=a.id, participant1_name=a.username,
                             participant2_id=b.id, participant2_name=b.username)
    client.force_login(me)
    data = client.get(reverse('tournaments:hub_bracket_api', kwargs={'slug': tournament.slug})).json()
    names = [r['round_name'] for r in data['rounds']]
    assert names == ['Semifinal', 'Final'], names
    assert data['rounds'][1]['matches'][0]['participant1']['name'] == 'TBD'


def test_a_registration_id_that_equals_another_entrants_user_id_does_not_claim_their_match(arena, client):
    """The viewer is registered but not drawn; their registration id equals a drawn player's user id.

    The hub must say they have no match, not "You vs <someone>" (matches store user ids here)."""
    from django.urls import reverse
    build, _, me, now = arena
    tournament, registration, bracket = build()
    drawn = [User.objects.create_user(username=f'dr{i}', email=f'dr{i}@example.test', password=None) for i in range(2)]
    # Make the viewer's registration id equal the first drawn player's user id.
    new_id = drawn[0].id
    Registration.objects.filter(pk=registration.pk).update(id=new_id)
    registration = Registration.objects.get(pk=new_id)
    Match.objects.create(tournament=tournament, bracket=bracket, round_number=1, match_number=1, state=Match.SCHEDULED,
                         participant1_id=drawn[0].id, participant1_name='Dr0',
                         participant2_id=drawn[1].id, participant2_name='Dr1',
                         scheduled_time=now + timedelta(hours=20))
    Registration.objects.create(tournament=tournament, user=drawn[0], status=Registration.CONFIRMED, registration_data={})
    Registration.objects.create(tournament=tournament, user=drawn[1], status=Registration.CONFIRMED, registration_data={})
    assert resolve(tournament, registration, me, now)['show'] is False
    from apps.tournaments.views.hub import _resolve_hub_participant_ids
    steps = _build_hub_lifecycle_pipeline(tournament, participant_ids=_resolve_hub_participant_ids(tournament, registration, me))
    assert steps['active_key'] == 'registered'
    client.force_login(me)
    data = client.get(reverse('tournaments:hub_matches_api', kwargs={'slug': tournament.slug})).json()
    assert data['active_matches'] == [] and not data.get('completed_matches')


def test_double_elimination_hub_bracket_keeps_winners_losers_and_grand_final_apart(arena, client):
    """The payload used to merge lanes by round number ("WB Quarterfinal" held losers matches, then "Round of 128")."""
    from django.urls import reverse
    from apps.tournaments.services import format_strategy as fs
    _, _, me, _ = arena
    organizer = User.objects.get(username='hs-org')
    game = Game.objects.get(slug='hub-state-game')
    now = timezone.now()
    t = Tournament.objects.create(
        name='Hub DE Cup', slug='hub-de-cup', organizer=organizer, game=game, format=Tournament.DOUBLE_ELIM,
        participation_type=Tournament.SOLO, max_participants=8, min_participants=2, status=Tournament.LIVE,
        registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=2), tournament_start=now - timedelta(days=1))
    for i in range(4):
        user = me if i == 0 else User.objects.create_user(username=f'de{i}', email=f'de{i}@example.test', password=None)
        Registration.objects.create(tournament=t, user=user, status=Registration.CONFIRMED, registration_data={})
    fs.DoubleEliminationStrategy().generate_fixtures(t, {})
    client.force_login(me)
    data = client.get(reverse('tournaments:hub_bracket_api', kwargs={'slug': t.slug})).json()
    lanes = [r['lane'] for r in data['rounds']]
    assert lanes == sorted(lanes, key={'winners': 0, 'losers': 1, 'grand_final': 2}.get)
    assert {'winners', 'losers', 'grand_final'} <= set(lanes)
    assert not any(r['round_name'].startswith('Round of') for r in data['rounds'])
    assert all(m.get('lane') == r['lane'] for r in data['rounds'] for m in r['matches'])


def test_battle_royale_hub_shows_lobby_results_not_tbd_cards(arena, client):
    from django.urls import reverse
    from apps.organizations.models import Team
    from apps.tournaments.services import format_strategy as fs
    from apps.tournaments.services.br_scoring_service import BRScoringService
    _, _, me, _ = arena
    organizer = User.objects.get(username='hs-org')
    game = Game.objects.get(slug='hub-state-game')
    now = timezone.now()
    t = Tournament.objects.create(
        name='Hub BR Cup', slug='hub-br-cup', organizer=organizer, game=game, format=Tournament.BATTLE_ROYALE,
        participation_type=Tournament.TEAM, max_participants=8, min_participants=2, status=Tournament.LIVE,
        registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=2), tournament_start=now - timedelta(days=1))
    teams = [Team.objects.create(name=f'Squad {i}', slug=f'hub-squad-{i}', game_id=game.id) for i in range(3)]
    regs = [Registration.objects.create(tournament=t, team_id=tm.id, status=Registration.CONFIRMED, registration_data={}) for tm in teams]
    fs.BattleRoyaleStrategy().generate_fixtures(t, {'lobbies_per_match_day': 2})
    lobby1 = Match.objects.filter(tournament=t).order_by('match_number').first()
    BRScoringService.apply_lobby_results(lobby1, [
        {'participant_id': teams[0].id, 'placement': 2, 'kills': 3},
        {'participant_id': teams[1].id, 'placement': 1, 'kills': 7},
        {'participant_id': teams[2].id, 'placement': 3, 'kills': 0}])
    client.force_login(organizer)
    data = client.get(reverse('tournaments:hub_bracket_api', kwargs={'slug': t.slug})).json()
    assert data['generated_mode'] == 'lobbies' and data['rounds'] == []
    done, waiting = data['lobbies'][0], data['lobbies'][1]
    assert done['completed'] and [r['name'] for r in done['results']] == ['Squad 1', 'Squad 0', 'Squad 2']
    assert [r['kills'] for r in done['results']] == [7, 3, 0]
    assert not waiting['completed'] and waiting['results'] == []


def test_organizer_who_is_not_playing_gets_the_event_view_not_a_players_match(arena, client):
    """Even when an id collides with a drawn player, staff never see "You vs", an entry pass or progress."""
    from django.urls import reverse

    build, match, me, now = arena
    tournament, _, bracket = build()
    match(tournament, bracket, state=Match.SCHEDULED, scheduled=False)
    client.force_login(User.objects.get(username='hs-org'))

    response = client.get(reverse('tournaments:tournament_hub', kwargs={'slug': tournament.slug}))

    command = response.context['hub_command_center']
    assert command['state_key'] == 'operations'
    assert command['title'] == '1 match needs a start time'
    assert command['opponent_name'] == '' and command['match_id'] is None
    assert command['cta_action'] == 'open_organizer'
    html = response.content.decode()
    assert 'hub-overview-id-pass' not in html and 'hub-lifecycle-progress' not in html


def test_organizer_who_also_plays_sees_their_match_only_in_the_player_view(arena, client):
    from django.urls import reverse

    build, match, me, now = arena
    tournament, _, bracket = build()
    match(tournament, bracket, state=Match.SCHEDULED)
    Tournament.objects.filter(pk=tournament.pk).update(organizer=me)
    client.force_login(me)
    url = reverse('tournaments:tournament_hub', kwargs={'slug': tournament.slug})

    staff = client.get(url).context['hub_command_center']
    player = client.get(url, {'view_as': 'participant'}).context['hub_command_center']

    assert staff['state_key'] == 'operations'
    assert player['state_key'] == 'scheduled' and player['title'] == 'You vs Rival'


def test_a_known_opponent_without_a_time_is_awaiting_schedule_until_one_is_set(arena):
    build, match, me, now = arena
    tournament, registration, bracket = build()
    fixture = match(tournament, bracket, state=Match.SCHEDULED, scheduled=False)

    waiting = resolve(tournament, registration, me, now)

    assert waiting['state_key'] == 'awaiting_schedule'
    assert waiting['title'] == 'You vs Rival'
    assert waiting['countdown_text'] == 'Not set yet' and not waiting['countdown_target']
    assert 'scheduled' not in waiting['subtitle'].lower()
    assert _build_hub_lifecycle_pipeline(tournament, command_center=waiting)['active_key'] == 'scheduled'

    for hours in (20, 44):  # first time, then rescheduled
        Match.objects.filter(pk=fixture.pk).update(scheduled_time=now + timedelta(hours=hours))
        timed = resolve(tournament, registration, me, now)
        assert timed['state_key'] == 'scheduled'
        assert timed['countdown_target'].startswith((now + timedelta(hours=hours)).isoformat()[:10])


@pytest.mark.parametrize("status", [Tournament.LIVE, Tournament.COMPLETED])
def test_knockout_standings_follow_the_hub_status(client, arena, status):
    from django.urls import reverse

    build, _, me, _ = arena
    tournament, _, _ = build(status)
    tournament.format = Tournament.GROUP_PLAYOFF
    tournament.save(update_fields=["format"])
    tournament.set_current_stage(Tournament.STAGE_KNOCKOUT, save=True)
    client.force_login(me)
    response = client.get(reverse("tournaments:tournament_hub", args=[tournament.slug]))
    assert response.status_code == 200
    assert (b"Knockout bracket is live" in response.content) == (status == Tournament.LIVE)
    assert b'id="hub-standings-playoff-title"' in response.content
    assert b'class="ol-avatar hub-header-avatar"' in response.content
