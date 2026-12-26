"""The room ID and password of a battle royale lobby: set in the TOC, shown to confirmed teams only."""
import pytest
from django.urls import reverse
from django.utils import timezone

from apps.games.models import Game
from apps.notifications.models import Notification
from apps.tournaments.models import Match, Registration, Tournament

pytestmark = pytest.mark.django_db


def test_room_details_reach_confirmed_players_only(client, django_user_model):
    make = lambda name: django_user_model.objects.create_user(username=name, email=f'{name}@example.com', password='x')
    organizer, player, waiting = make('br_org'), make('br_in'), make('br_wait')
    game = Game.objects.create(name='Room BR', slug='room-br', display_name='Room BR', short_code='RBR', category='BR', game_type='BATTLE_ROYALE')
    now = timezone.now()
    event = Tournament.objects.create(
        name='Room BR Cup', slug='room-br-cup', organizer=organizer, game=game, format=Tournament.BATTLE_ROYALE, participation_type='solo',
        status='live', max_participants=16, registration_start=now, registration_end=now, tournament_start=now)
    Registration.objects.create(tournament=event, user=player, status=Registration.CONFIRMED)
    Registration.objects.create(tournament=event, user=waiting, status=Registration.PENDING)
    lobby = Match.objects.create(tournament=event, round_number=1, match_number=1, state=Match.SCHEDULED, scheduled_time=now,
                                 lobby_info={'br_session': True, 'session_number': 1})
    url, hub = f'/api/toc/{event.slug}/brackets/br-room/', reverse('tournaments:hub_matches_api', args=[event.slug])
    code, word = '774421', 'gg12'
    room = {'match_id': lobby.id, 'lobby_code': code, 'password': word, 'map_name': 'Bermuda'}

    client.force_login(player)
    assert client.post(url, room, content_type='application/json').status_code == 403
    client.force_login(organizer)
    assert client.post(url, room, content_type='application/json').json() == {'notified': 1}
    assert client.post(url, {**room, 'map_name': 'Purgatory'}, content_type='application/json').json() == {'notified': 0}
    assert list(Notification.objects.filter(title__contains='Lobby 1 is open').values_list('recipient__username', flat=True)) == ['br_in']

    # A private note, the room note, and opening the lobby again: all three used to share one field.
    match_api = f'/api/toc/{event.slug}/matches/{lobby.id}/'
    lobby.refresh_from_db()
    lobby.lobby_info = {**lobby.lobby_info, 'notes': 'Join on time'}
    lobby.save()
    assert client.post(f'{match_api}add-note/', {'text': 'Watch this player'}, content_type='application/json').status_code == 200
    assert [note['text'] for note in client.get(f'{match_api}detail/').json()['notes']] == ['Watch this player']

    client.force_login(player)
    assert 'Watch this player' not in client.get(hub).content.decode()
    seen = client.get(hub).json()['br_lobbies'][0]
    assert (seen['room_code'], seen['room_password'], seen['map_name']) == ('774421', 'gg12', 'Purgatory')
    home, page = reverse('tournaments:tournament_hub', args=[event.slug]), reverse('tournaments:detail', args=[event.slug])
    assert 'Room ID 774421, password gg12' in client.get(home).content.decode()
    assert 'Your next lobby' in client.get(page).content.decode()
    client.force_login(waiting)
    for url in (hub, home, page):
        assert '774421' not in client.get(url).content.decode()


def test_scored_lobbies_give_one_table_everywhere_and_greet_the_winner(client, django_user_model):
    from apps.tournaments.services.placement_service import PlacementService
    from apps.tournaments.views.detail import TournamentDetailView

    make = lambda name: django_user_model.objects.create_user(username=name, email=f'{name}@example.com', password='x')
    organizer, first, second = make('tb_org'), make('tb_one'), make('tb_two')
    game = Game.objects.create(name='Table BR', slug='table-br', display_name='Table BR', short_code='TBR', category='BR', game_type='BATTLE_ROYALE')
    now = timezone.now()
    event = Tournament.objects.create(
        name='Table BR Cup', slug='table-br-cup', organizer=organizer, game=game, format=Tournament.BATTLE_ROYALE, participation_type='solo',
        status='registration_closed', max_participants=16, registration_start=now, registration_end=now,
        tournament_start=now + timezone.timedelta(days=1))
    entries = [Registration.objects.create(tournament=event, user=user, status=Registration.CONFIRMED) for user in (first, second)]
    client.force_login(organizer)
    api = f'/api/toc/{event.slug}/'
    made = client.post(f'{api}brackets/generate/', {}, content_type='application/json')
    assert made.status_code in (200, 201), made.content
    lobbies = list(Match.objects.filter(tournament=event))
    refused = client.post(f'{api}prizes/publish/', {}, content_type='application/json')
    assert refused.status_code == 400 and 'not finished' in refused.json()['error']
    for lobby in lobbies:
        score = {'match_id': lobby.id, 'results': [
            {'participant_id': entry.user_id, 'placement': place, 'kills': 9 - place} for place, entry in enumerate(entries, 1)]}
        assert client.post(f'{api}brackets/br-score-entry/', score, content_type='application/json').status_code == 200
    assert client.post(f'{api}prizes/publish/', {}, content_type='application/json').status_code == 200
    event.refresh_from_db()
    assert event.status == Tournament.COMPLETED  # it never went live, but its places are published

    rows = TournamentDetailView()._get_standings_context(event)['standings_primary']
    client.force_login(first)
    hub = client.get(reverse('tournaments:hub_standings_api', args=[event.slug])).json()
    table = hub['groups'][0]
    assert [(r['name'], r['kill_difference'], str(r['points'])) for r in rows] == [(r['name'], r['diff'], r['points']) for r in table['standings']]
    assert rows[0]['kill_difference'] == 8 * len(lobbies) and rows[0]['points'] > rows[1]['points'] > 0
    assert (hub['diff_label'], table['advancement_count']) == ('Kills', 0)

    assert PlacementService.standings_payload(event)['winner']['registration_id'] == entries[0].id
    page = reverse('tournaments:tournament_hub', args=[event.slug])
    assert 'You won' in client.get(page).content.decode()
    client.force_login(second)
    assert 'You finished second' in client.get(page).content.decode()

    # A lobby is told by who won it, never as "TBD vs TBD".
    client.logout()
    for public in ('tournaments:detail', 'tournaments:results'):
        html = client.get(reverse(public, args=[event.slug])).content.decode()
        assert 'TBD' not in html and '8 kills' in html and 'tb_one' in html


def test_the_lineup_is_final_once_the_event_is_over():
    from types import SimpleNamespace as Row
    from apps.tournaments.views.hub import _roster_locked

    team = Row(roster_locked=False)
    assert [_roster_locked(Row(status=s), team) for s in ('live', 'completed', 'cancelled')] == [False, True, True]
    assert _roster_locked(Row(status='live'), Row(roster_locked=True))
