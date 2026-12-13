"""Duo tournaments (CL-04): pair registration, no double entry, organizer pairing, play and stats for both players."""
import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client

from apps.leaderboards.models import UserMatchHistory, UserStats
from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.models.join_link import TournamentJoinLink
from apps.tournaments.services import competition_service as cs
from apps.tournaments.services import duo_service as duo, quick_join_copy
from apps.tournaments.tests.test_competition_ops import _import_all, _match, _win
from apps.tournaments.tests.test_quick_join import PW, _game, _join, _tournament, _url

User = get_user_model()
pytestmark = pytest.mark.django_db


def _player(name):
    return User.objects.create_user(username=name, email=f'{name}@example.com', password=PW)


def _client(user):
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def cup():
    organizer = _player('duo_org')
    tournament = _tournament(_game(slug='ef-duo'), organizer, slug='duo-cup', max_participants=4)
    duo.set_duo(tournament, True)
    tournament.refresh_from_db()
    link = TournamentJoinLink.objects.create(tournament=tournament, label='t', created_by=organizer)
    return organizer, tournament, link


def _invite(link, captain, gid='ABCD-100-000-001'):
    """The captain joins as 'I have a partner' and gets the partner link."""
    response = _join(_client(captain), link, gid, f'{captain.username}-ign', duo_mode='invite')
    assert response.status_code == 200 and response.context['t']['invite_title'].encode() in response.content
    return response.context['invite_url']


def _accept(link, url, partner, gid):
    client = _client(partner)
    client.get(url)  # opening the link remembers the invite for this visitor
    response = _join(client, link, gid, f'{partner.username}-ign')
    return client, response


def _pair(tournament, link, i):
    captain, partner = _player(f'cap{i}'), _player(f'par{i}')
    url = _invite(link, captain, f'ABCD-{i}00-000-001')
    _accept(link, url, partner, f'ABCD-{i}00-000-002')
    return Registration.objects.get(tournament=tournament, user=captain)


def test_partner_link_makes_one_pair_entry_and_takes_one_seat(cup):
    _, tournament, link = cup
    captain, partner = _player('cap'), _player('par')
    url = _invite(link, captain)
    assert not Registration.objects.filter(tournament=tournament).exists()  # an unanswered invite costs no seat
    client, response = _accept(link, url, partner, 'ABCD-200-000-002')
    assert response.status_code == 302
    reg = Registration.objects.get(tournament=tournament)
    assert (reg.user, reg.partner) == (captain, partner)
    assert reg.registration_data['partner_ign'] == 'par-ign' and reg.registration_data['ign'] == 'cap-ign'
    page = client.get(_url(link)).content.decode()  # partner sees the pair, not a join form
    assert 'cap-ign &amp; par-ign' in page
    assert 'Join tournament' not in page


def test_nobody_can_be_entered_twice(cup):
    _, tournament, link = cup
    first = _pair(tournament, link, 1)
    # a partner cannot also register alone, by any route that goes through the registration service
    from apps.tournaments.services.registration_service import RegistrationService
    with pytest.raises(Exception, match='already'):
        RegistrationService.register_participant(tournament_id=tournament.id, user=first.partner, registration_data={})
    # a second invite cannot take a player who is already a partner or a captain
    other = _player('other')
    url = _invite(link, other, 'ABCD-300-000-001')
    _, response = _accept(link, url, first.partner, 'ABCD-300-000-009')
    assert Registration.objects.filter(tournament=tournament).count() == 1
    _, response = _accept(link, url, first.user, 'ABCD-300-000-008')
    assert Registration.objects.filter(tournament=tournament).count() == 1
    # the database refuses the same partner in two entries
    with pytest.raises(IntegrityError), transaction.atomic():
        Registration.objects.create(tournament=tournament, user=other, partner=first.partner)


def test_a_partner_link_is_single_use_and_not_for_yourself(cup):
    _, tournament, link = cup
    captain, p1, p2 = _player('capx'), _player('p1x'), _player('p2x')
    url = _invite(link, captain)
    client = _client(captain)
    client.get(url)
    own = _join(client, link, 'ABCD-400-000-001', 'x')  # the captain follows their own link
    assert b'Send this to your partner' in own.content or own.status_code == 200
    assert not Registration.objects.filter(tournament=tournament).exists()
    _accept(link, url, p1, 'ABCD-400-000-002')
    _accept(link, url, p2, 'ABCD-400-000-003')  # captain already has a partner
    reg = Registration.objects.get(tournament=tournament)
    assert reg.partner == p1
    assert not Registration.objects.filter(tournament=tournament, partner=p2).exists()


def test_tampered_or_stale_invites_are_refused(cup):
    _, tournament, link = cup
    captain, partner = _player('capt'), _player('part')
    url = _invite(link, captain)
    token = url.split('?pair=')[1]
    assert duo.read_invite(token).pk == captain.pk
    assert duo.read_invite(token[:-3] + 'abc') is None
    assert duo.read_invite('') is None
    _accept(link, url.replace(token, token[:-3] + 'abc'), partner, 'ABCD-500-000-002')
    assert not Registration.objects.filter(tournament=tournament).exists()


def test_need_a_partner_then_the_organizer_pairs_two_players(cup):
    organizer, tournament, link = cup
    a, b, c = _player('na'), _player('nb'), _player('nc')
    for i, user in enumerate((a, b, c)):
        _join(_client(user), link, f'ABCD-60{i}-000-001', f'{user.username}-ign', duo_mode='need')
    waiting = duo.waiting_for_partner(tournament)
    assert [r.user for r in waiting] == [a, b, c]
    pair = duo.pair_players(tournament, organizer, waiting[0].pk, waiting[1].pk)
    assert (pair.user, pair.partner) == (a, b)
    assert Registration.objects.get(tournament=tournament, user=b).status == Registration.CANCELLED
    assert [r.user for r in duo.waiting_for_partner(tournament)] == [c]
    with pytest.raises(duo.DuoError):  # already paired
        duo.pair_players(tournament, organizer, pair.pk, waiting[2].pk)
    with pytest.raises(duo.DuoError):
        duo.pair_players(tournament, organizer, waiting[2].pk, waiting[2].pk)
    assert 'na-ign &amp; nb-ign' in _client(b).get(_url(link)).content.decode()


def test_duo_can_only_change_before_the_draw(cup):
    organizer, tournament, link = cup
    pairs = [_pair(tournament, link, i) for i in range(4)]
    for reg in pairs:
        Registration.objects.filter(pk=reg.pk).update(status=Registration.CONFIRMED)
    cs.set_config(tournament, pool_size=4, final_ops=cs.FRIEND, lobby=False, evidence='optional')
    cs.make_draw(tournament, organizer)
    with pytest.raises(duo.DuoError, match='draw is made'):
        duo.set_duo(tournament, False)


def test_pairs_play_the_pool_and_both_players_get_history_and_stats(cup, django_capture_on_commit_callbacks):
    organizer, tournament, link = cup
    pairs = [_pair(tournament, link, i) for i in range(4)]
    Registration.objects.filter(tournament=tournament).update(status=Registration.CONFIRMED)
    cs.set_config(tournament, pool_size=4, final_ops=cs.FRIEND, lobby=False, evidence='optional')
    draw = cs.make_draw(tournament, organizer)
    names = cs.names(draw)
    assert all(' & ' in n for n in names.values())  # every entry is shown as "A & B"
    _import_all(tournament, organizer, draw)
    m1 = _match(tournament, 1, 1)
    with django_capture_on_commit_callbacks(execute=True):
        _win(tournament, organizer, m1)
    m1.refresh_from_db()
    winner = Registration.objects.get(tournament=tournament, user_id=m1.winner_id)
    loser_id = m1.participant2_id if m1.winner_id == m1.participant1_id else m1.participant1_id
    loser = Registration.objects.get(tournament=tournament, user_id=loser_id)
    rows = UserMatchHistory.objects.filter(match=m1)
    assert sorted(rows.values_list('user_id', flat=True)) == sorted([winner.user_id, winner.partner_id, loser.user_id, loser.partner_id])
    assert set(rows.filter(is_winner=True).values_list('user_id', flat=True)) == {winner.user_id, winner.partner_id}
    for user_id in (winner.user_id, winner.partner_id):
        stats = UserStats.objects.get(user_id=user_id, game_slug=tournament.game.slug)
        assert (stats.matches_played, stats.matches_won) == (1, 1)
    # correction: the other pair now won, and nobody is counted twice
    m1.refresh_from_db()
    with django_capture_on_commit_callbacks(execute=True):
        cs.record_result(tournament, organizer, m1, kind='score', score1=0 if m1.winner_id == m1.participant1_id else 3,
                         score2=3 if m1.winner_id == m1.participant1_id else 0)
    assert UserMatchHistory.objects.filter(match=m1).count() == 4
    for player in (winner.user_id, winner.partner_id):
        stats = UserStats.objects.get(user_id=player, game_slug=tournament.game.slug)
        assert (stats.matches_played, stats.matches_won) == (1, 0)


def test_partner_sees_the_play_page_and_their_pairs_matches(cup):
    organizer, tournament, link = cup
    for i in range(4):
        _pair(tournament, link, i)
    Registration.objects.filter(tournament=tournament).update(status=Registration.CONFIRMED)
    cs.set_config(tournament, pool_size=4, final_ops=cs.FRIEND, lobby=False, evidence='optional')
    draw = _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    reg = Registration.objects.get(tournament=tournament, user__username='cap0')
    assert cs.participant_id(tournament, reg.partner) == reg.user_id
    page = _client(reg.partner).get(f'/tournaments/{tournament.slug}/play/')
    assert page.status_code == 200 and page.context['mine'] == reg.user_id and page.context['current'] is not None
    stranger = _client(_player('stranger')).get(f'/tournaments/{tournament.slug}/play/')
    assert stranger.status_code == 404


def test_solo_tournaments_are_unchanged(db):
    organizer = _player('solo_org')
    tournament = _tournament(_game(slug='ef-solo'), organizer, slug='solo-cup')
    link = TournamentJoinLink.objects.create(tournament=tournament, label='t', created_by=organizer)
    user = _player('soloist')
    response = _join(_client(user), link, 'ABCD-700-000-001', 'soloist-ign')
    assert response.status_code == 302
    reg = Registration.objects.get(tournament=tournament)
    assert reg.partner_id is None and 'duo' not in reg.registration_data


def test_results_name_the_pair_not_just_the_captain(cup):
    _, tournament, link = cup
    reg = _pair(tournament, link, 9)
    assert reg.entry_label == 'cap9-ign & par9-ign'
    from apps.tournaments.services.placement_service import _registration_label
    assert _registration_label(reg) == 'cap9-ign & par9-ign'


def test_a_pair_is_queued_only_when_both_partners_saw_the_waitlist(cup):
    _, tournament, link = cup
    Tournament.objects.filter(pk=tournament.pk).update(max_participants=2)
    captain, partner = _player('capw'), _player('parw')
    old_url = _invite(link, captain)  # made while there was still room
    for i in range(2):
        Registration.objects.create(tournament=tournament, user=_player(f'seat{i}'), status=Registration.CONFIRMED,
                                    registration_data={})

    client = _client(partner)
    client.get(old_url)
    response = _join(client, link, 'ABCD-600-000-002', 'parw-ign', waitlist_ack='1')
    assert response.context['error'] == quick_join_copy.COPY['bn']['partner_waitlist']
    assert not Registration.objects.filter(tournament=tournament, user=captain).exists()

    again = _join(_client(captain), link, 'ABCD-600-000-001', 'capw-ign', duo_mode='invite', waitlist_ack='1')
    client.get(again.context['invite_url'])
    unasked = _join(client, link, 'ABCD-600-000-002', 'parw-ign')  # the partner's page predates the event filling
    assert unasked.context['error'] == quick_join_copy.COPY['bn']['waitlist_confirm']
    _join(client, link, 'ABCD-600-000-002', 'parw-ign', waitlist_ack='1')
    registration = Registration.objects.get(tournament=tournament, user=captain)
    assert (registration.status, registration.partner) == (Registration.WAITLISTED, partner)
