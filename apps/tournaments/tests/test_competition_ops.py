"""Competition operations (CL-03): native Custom Tournament pools, hybrid finals, rooms and organizer results."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.brackets.models import BracketNode
from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.models.competition import ExternalRoom, PoolDraw
from apps.tournaments.services import competition_service as cs
from django.urls import reverse

from apps.tournaments.tests.test_quick_join import PW, _game, _tournament

User = get_user_model()


def _world(players, pool_size=8, final_ops=cs.FRIEND, slug='ops-cup', **config):
    organizer = User.objects.create_user(username=f'{slug}-org', email=f'{slug}-org@example.com', password=PW)
    game = _game(slug=f'ef-{slug}')
    tournament = _tournament(game, organizer, slug=slug, max_participants=max(players, 2))
    users = []
    for i in range(players):
        user = User.objects.create_user(username=f'{slug}-p{i}', email=f'{slug}-p{i}@example.com', password=PW)
        Registration.objects.create(tournament=tournament, user=user, status=Registration.CONFIRMED)
        users.append(user)
    cs.set_config(tournament, pool_size=pool_size, final_ops=final_ops, lobby=config.get('lobby', False),
                  evidence=config.get('evidence', 'optional'), third_place=config.get('third_place', False))
    tournament.refresh_from_db()
    return organizer, tournament, users


def _adjacent_pairs(members):
    return [members[i:i + 2] for i in range(0, len(members), 2)]


def _import_all(tournament, organizer, draw, reverse=False):
    for block, members in draw.pools.items():
        members = list(reversed(members)) if reverse else members
        draw = cs.import_pairs(tournament, organizer, block, _adjacent_pairs(members))
    return draw


def _match(tournament, round_number, number):
    return Match.objects.get(tournament=tournament, bracket__isnull=False, round_number=round_number, match_number=number)


def _win(tournament, organizer, match, side=1):
    match.refresh_from_db()
    return cs.record_result(tournament, organizer, match, kind='score', score1=2 if side == 1 else 0, score2=0 if side == 1 else 2)


def _play_round(tournament, organizer, round_number, side=1):
    for m in Match.objects.filter(tournament=tournament, bracket__isnull=False, round_number=round_number).order_by('match_number'):
        _win(tournament, organizer, m, side)


# ---------------------------------------------------------------- layout and draw

@pytest.mark.django_db
@pytest.mark.parametrize('players,size,final_ops,message', [
    (12, 8, cs.FRIEND, 'full groups of 8'),
    (24, 8, cs.FRIEND, '3 pools cannot meet'),
    (16, 8, cs.CUSTOM, '4 or 8 pool winners'),
    (6, 8, cs.FRIEND, 'full groups of 8'),
])
def test_layout_refuses_shapes_the_game_cannot_run(players, size, final_ops, message):
    organizer, tournament, _ = _world(players, size, final_ops, slug=f'bad-{players}-{size}-{final_ops[:3]}')
    with pytest.raises(cs.CompetitionError, match=message):
        cs.make_draw(tournament, organizer)
    assert not PoolDraw.objects.filter(tournament=tournament).exists()


@pytest.mark.django_db
def test_draw_is_frozen_reproducible_and_reset_is_audited():
    organizer, tournament, users = _world(16)
    draw = cs.make_draw(tournament, organizer, seed='fixed-seed')
    assert list(draw.pools) == ['A', 'B'] and all(len(v) == 8 for v in draw.pools.values())
    assert sorted(p for v in draw.pools.values() for p in v) == sorted(u.id for u in users)
    assert cs.allocate(draw.roster, 'fixed-seed', 8) == draw.pools  # anyone can re-run it from the record
    assert draw.roster_hash == cs.roster_hash(cs.confirmed_roster(tournament))
    with pytest.raises(cs.CompetitionError, match='already made'):
        cs.make_draw(tournament, organizer)
    with pytest.raises(cs.CompetitionError, match='Reset it'):
        cs.set_config(tournament, pool_size=4, final_ops=cs.FRIEND, lobby=False, evidence='optional')
    with pytest.raises(cs.CompetitionError, match='Say why'):
        cs.reset_draw(tournament, organizer, '')
    cs.reset_draw(tournament, organizer, 'late withdrawal')
    second = cs.make_draw(tournament, organizer)
    old = PoolDraw.objects.get(pk=draw.pk)
    assert old.reset_reason == 'late withdrawal' and old.reset_by == organizer
    assert cs.active_draw(tournament).pk == second.pk
    _import_all(tournament, organizer, second)
    with pytest.raises(cs.CompetitionError, match='bracket is built'):
        cs.reset_draw(tournament, organizer, 'too late')


@pytest.mark.django_db
def test_four_player_pools_for_sixteen():
    organizer, tournament, _ = _world(16, pool_size=4, slug='fours')
    draw = cs.make_draw(tournament, organizer)
    assert list(draw.pools) == ['A', 'B', 'C', 'D'] and all(len(v) == 4 for v in draw.pools.values())


# ---------------------------------------------------------------- pairings

@pytest.mark.django_db
def test_no_fixture_until_every_pool_has_its_in_game_pairs():
    organizer, tournament, _ = _world(16)
    draw = cs.make_draw(tournament, organizer)
    a, b = draw.pools['A'], draw.pools['B']
    for bad in ([[a[0], a[1]]] * 4,                                  # duplicates
                _adjacent_pairs(a[:6] + [b[0], b[1]]),               # a player from another pool
                _adjacent_pairs(a[:6]) + [[a[6], a[6]]]):            # someone missing
        with pytest.raises(cs.CompetitionError, match='exactly one pair'):
            cs.import_pairs(tournament, organizer, 'A', bad)
    pairs_a = [[a[0], a[7]], [a[3], a[1]], [a[2], a[6]], [a[5], a[4]]]
    cs.import_pairs(tournament, organizer, 'A', pairs_a)
    assert not Match.objects.filter(tournament=tournament).exists()  # pool B still waits for its real pairs
    cs.import_pairs(tournament, organizer, 'B', _adjacent_pairs(b))
    r1 = list(BracketNode.objects.filter(bracket__tournament=tournament, round_number=1).order_by('match_number_in_round'))
    assert [[n.participant1_id, n.participant2_id] for n in r1] == pairs_a + _adjacent_pairs(b)
    assert Match.objects.filter(tournament=tournament, round_number=1).count() == 8
    # re-pairing a pool before any of its matches started is allowed and logged
    from apps.tournaments.models.bracket_edit_log import BracketEditLog
    cs.import_pairs(tournament, organizer, 'A', _adjacent_pairs(a))
    assert _match(tournament, 1, 1).participant1_id == a[0] and _match(tournament, 1, 1).participant2_id == a[1]
    assert BracketEditLog.objects.filter(user_id=organizer.id, operation='swap').exists()
    _win(tournament, organizer, _match(tournament, 1, 1))
    with pytest.raises(cs.CompetitionError, match='has started'):
        cs.import_pairs(tournament, organizer, 'A', _adjacent_pairs(list(reversed(a))))


# ---------------------------------------------------------------- results and stages

@pytest.mark.django_db
def test_sixteen_players_two_pools_and_friend_match_final():
    organizer, tournament, users = _world(16, slug='hybrid16')
    draw = _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    first = _match(tournament, 1, 1)
    # level score: penalties decide, and are recorded
    with pytest.raises(cs.CompetitionError, match='penalties'):
        cs.record_result(tournament, organizer, first, kind='score', score1=1, score2=1)
    cs.record_result(tournament, organizer, first, kind='score', score1=1, score2=1, winner_side=2, pens=(3, 4))
    first.refresh_from_db()
    assert first.winner_id == first.participant2_id
    assert first.lobby_info['result']['decided_by'] == 'penalties' and first.lobby_info['result']['penalties'] == [3, 4]
    # walkover and disqualification
    second = _match(tournament, 1, 2)
    cs.record_result(tournament, organizer, second, kind='walkover', winner_side=1)
    third = _match(tournament, 1, 3)
    cs.record_result(tournament, organizer, third, kind='dq', winner_side=2)
    second.refresh_from_db(); third.refresh_from_db()
    assert second.winner_id == second.participant1_id and third.winner_id == third.participant2_id
    assert third.lobby_info['result']['decided_by'] == 'disqualification'
    _win(tournament, organizer, _match(tournament, 1, 4))
    for m in range(5, 9):
        _win(tournament, organizer, _match(tournament, 1, m))
    # winners stay inside their pool subtree
    pool_a = set(draw.pools['A'])
    r2 = Match.objects.filter(tournament=tournament, round_number=2).order_by('match_number')
    assert {r2[0].participant1_id, r2[0].participant2_id, r2[1].participant1_id, r2[1].participant2_id} <= pool_a
    _play_round(tournament, organizer, 2)
    _play_round(tournament, organizer, 3)
    final = _match(tournament, 4, 1)
    assert final.participant1_id in pool_a and final.participant2_id in set(draw.pools['B'])
    assert not cs.awaiting_pairs(tournament, draw, cs.FINAL)  # Friend Match final: OwnLobby sets the pair
    _win(tournament, organizer, final, side=2)
    final.refresh_from_db()
    assert final.state == Match.COMPLETED and final.winner_id == final.participant2_id
    # player stats are read from these Match rows (solo participant = user id)
    from apps.user_profile.services.tournament_stats import TournamentStatsService
    champion = TournamentStatsService._compute_match_stats(final.participant2_id)
    runner_up = TournamentStatsService._compute_match_stats(final.participant1_id)
    assert (champion['matches_played'], champion['matches_won']) == (4, 4)
    assert (runner_up['matches_played'], runner_up['matches_won']) == (4, 3)


@pytest.mark.django_db
def test_thirty_two_players_custom_tournament_final_waits_for_its_pairs():
    organizer, tournament, _ = _world(32, final_ops=cs.CUSTOM, slug='hybrid32')
    draw = _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    for r in (1, 2, 3):
        _play_round(tournament, organizer, r)
    winners = cs.final_entrants(tournament, cs.active_draw(tournament))
    assert len(winners) == 4
    semi = _match(tournament, 4, 1)
    with pytest.raises(cs.CompetitionError, match='in-game pairs'):
        _win(tournament, organizer, semi)
    with pytest.raises(cs.CompetitionError, match='exactly one pair'):
        cs.import_pairs(tournament, organizer, cs.FINAL, [[winners[0], winners[1]]])
    in_game = [[winners[0], winners[3]], [winners[2], winners[1]]]
    cs.import_pairs(tournament, organizer, cs.FINAL, in_game)
    semis = [_match(tournament, 4, 1), _match(tournament, 4, 2)]
    assert [[m.participant1_id, m.participant2_id] for m in semis] == in_game
    _play_round(tournament, organizer, 4)
    final = _match(tournament, 5, 1)
    assert {final.participant1_id, final.participant2_id} == {winners[0], winners[2]}


@pytest.mark.django_db
def test_corrections_are_blocked_once_the_next_match_started():
    organizer, tournament, _ = _world(8, slug='fix8')
    _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    m1 = _match(tournament, 1, 1)
    _win(tournament, organizer, m1, side=1)
    _win(tournament, organizer, m1, side=2)  # correction before anything downstream: fine
    m1.refresh_from_db()
    assert m1.winner_id == m1.participant2_id
    _win(tournament, organizer, _match(tournament, 1, 2))
    _win(tournament, organizer, _match(tournament, 2, 1))
    with pytest.raises(cs.CompetitionError, match='no longer change'):
        _win(tournament, organizer, m1, side=1)


@pytest.mark.django_db
def test_required_evidence_blocks_a_score_without_a_screenshot():
    organizer, tournament, _ = _world(8, slug='proof8', evidence='required')
    _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    with pytest.raises(cs.CompetitionError, match='screenshot'):
        _win(tournament, organizer, _match(tournament, 1, 1))


# ---------------------------------------------------------------- rooms

@pytest.mark.django_db
def test_room_password_only_for_that_pool_and_staff_and_expiry_warnings():
    organizer, tournament, users = _world(16, slug='rooms16')
    draw = cs.make_draw(tournament, organizer)
    with pytest.raises(cs.CompetitionError, match='8 digits'):
        cs.save_room(tournament, organizer, 'A', game_tournament_id='123456', password='12ab')
    room = cs.save_room(tournament, organizer, 'A', game_tournament_id='123456', password='2468')
    assert cs.room_state(room) == 'ready'
    by_id = {u.id: u for u in users}
    in_a, in_b = by_id[draw.pools['A'][0]], by_id[draw.pools['B'][0]]
    outsider = User.objects.create_user(username='rooms-out', email='rooms-out@example.com', password=PW)
    assert cs.can_see_room(tournament, in_a, 'A')
    assert not cs.can_see_room(tournament, in_b, 'A')
    assert not cs.can_see_room(tournament, outsider, 'A')
    assert cs.can_see_room(tournament, organizer, 'A')
    room.opened_at = timezone.now() - timedelta(hours=150)
    assert cs.room_state(room) == 'expiring'
    room.opened_at = timezone.now() - timedelta(hours=169)
    assert cs.room_state(room) == 'expired'
    with pytest.raises(cs.CompetitionError, match='Unknown'):
        cs.save_room(tournament, organizer, cs.FINAL, game_tournament_id='9')  # Friend Match final has no room
    assert ExternalRoom.objects.filter(tournament=tournament).count() == 1


@pytest.mark.django_db
def test_tournaments_without_the_block_keep_managed_behaviour():
    organizer = User.objects.create_user(username='plain-org', email='plain-org@example.com', password=PW)
    tournament = _tournament(_game(slug='ef-plain'), organizer, slug='plain-cup')
    assert not cs.is_external_competition(tournament)
    assert cs.lobby_enabled(tournament)



@pytest.mark.django_db
def test_third_place_match_belongs_to_the_final_stage():
    organizer, tournament, _ = _world(16, slug='bronze16', third_place=True)
    draw = _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    for r in (1, 2, 3):
        _play_round(tournament, organizer, r)
    bronze = Match.objects.get(tournament=tournament, lobby_info__third_place_match=True)
    assert cs.block_of_match(tournament, draw, bronze) == cs.FINAL
    final_block = cs.board(tournament)['blocks'][-1]
    assert final_block['rounds'][-1]['label'] == 'Third place'
    assert [r['label'] for r in cs.board(tournament)['blocks'][0]['rounds']] == ['Round 1', 'Round 2', 'Pool final']
    cs.record_result(tournament, organizer, bronze, kind='walkover', winner_side=2)
    bronze.refresh_from_db()
    assert bronze.winner_id == bronze.participant2_id


# ---------------------------------------------------------------- pages and the lobby guard

def _post(client, tournament, **data):
    return client.post(reverse('toc:competition', kwargs={'slug': tournament.slug}), data)


@pytest.mark.django_db
def test_organizer_page_runs_setup_draw_pairs_and_results(client):
    organizer, tournament, users = _world(8, slug='page8')
    url = reverse('toc:competition', kwargs={'slug': tournament.slug})
    client.force_login(users[0])
    assert client.get(url).status_code == 404  # players never reach organizer tools
    client.force_login(organizer)
    assert b'Draw pools' in client.get(url).content
    resp = _post(client, tournament, step='setup', pool_size='8', final_ops=cs.FRIEND, evidence='off', lobby='on')
    assert resp.status_code == 302 and cs.get_config(Tournament.objects.get(pk=tournament.pk))['lobby'] is True
    assert _post(client, tournament, step='draw').status_code == 302
    draw = cs.active_draw(tournament)
    resp = _post(client, tournament, step='room', block='A', game_tournament_id='77123', password='12x')
    assert b'8 digits' in resp.content and not ExternalRoom.objects.filter(tournament=tournament).exists()
    _post(client, tournament, step='room', block='A', game_tournament_id='77123', password='1234')
    members = draw.pools['A']
    pairs = {f'{side}{i}': members[2 * i + (side == 'b')] for i in range(4) for side in 'ab'}
    resp = _post(client, tournament, step='pairs', block='A', count='4', at='block-A', **pairs)
    assert resp.status_code == 302 and resp['Location'].endswith('?ok=pairs#block-A')
    first = _match(tournament, 1, 1)
    resp = _post(client, tournament, step='result', match=first.id, s1='1', s2='1')
    assert b'penalty score' in resp.content
    _post(client, tournament, step='result', match=first.id, s1='1', s2='1', p1='5', p2='4')
    first.refresh_from_db()
    assert first.winner_id == first.participant1_id and first.lobby_info['result']['penalties'] == [5, 4]
    page = client.get(url).content
    assert b'77123' in page and b'Penalties 5' in page
    # a match id from another tournament is refused (no cross-tournament writes)
    other_org, other, _ = _world(8, slug='xpage')
    _import_all(other, other_org, cs.make_draw(other, other_org))
    stray = _match(other, 1, 1)
    assert b'Unknown match' in _post(client, tournament, step='result', match=stray.id, s1='1', s2='0').content
    stray.refresh_from_db()
    assert stray.state == Match.SCHEDULED


@pytest.mark.django_db
def test_play_page_shows_the_room_only_to_its_pool(client):
    organizer, tournament, users = _world(16, slug='play16')
    draw = _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    cs.save_room(tournament, organizer, 'A', game_tournament_id='55001', password='97531')
    by_id = {u.id: u for u in users}
    url = reverse('tournaments:play', kwargs={'slug': tournament.slug})
    assert client.get(url).status_code == 302  # sign in first
    client.force_login(by_id[draw.pools['A'][0]])
    page = client.get(url).content
    assert b'55001' in page and b'97531' in page and b'Pool A' in page
    assert _match(tournament, 1, 1).participant2_name.encode() in page  # the opponent
    client.force_login(by_id[draw.pools['B'][0]])
    page = client.get(url).content
    assert b'97531' not in page and b'Pool B' in page and b'post the in-game tournament ID' in page
    outsider = User.objects.create_user(username='play-out', email='play-out@example.com', password=PW)
    client.force_login(outsider)
    assert client.get(url).status_code == 404


@pytest.mark.django_db
def test_lobby_off_sends_players_to_play_and_keeps_staff_access(client):
    organizer, tournament, users = _world(8, slug='guard8')
    _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    match = _match(tournament, 1, 1)
    player = User.objects.get(pk=match.participant1_id)
    room = reverse('tournaments:match_room', kwargs={'slug': tournament.slug, 'match_id': match.id})
    submit = reverse('tournaments:submit_result', kwargs={'slug': tournament.slug, 'match_id': match.id})
    client.force_login(player)
    resp = client.get(room)
    assert resp.status_code == 302 and resp['Location'] == reverse('tournaments:play', kwargs={'slug': tournament.slug})
    assert client.post(submit, {'score': '2-0'}).status_code == 403
    match.refresh_from_db()
    assert match.state == Match.SCHEDULED  # nothing reached the result path
    client.force_login(organizer)
    resp = client.get(room)
    assert resp.get('Location', '') != reverse('tournaments:play', kwargs={'slug': tournament.slug})
    # with the lobby on, players keep the match room
    cs.set_config(tournament, pool_size=8, final_ops=cs.FRIEND, lobby=True, evidence='optional')
    client.force_login(player)
    resp = client.get(room)
    assert not (resp.status_code == 302 and resp['Location'].endswith('/play/'))


@pytest.mark.django_db
def test_player_stats_and_history_follow_results_and_corrections(django_capture_on_commit_callbacks):
    from apps.leaderboards.models import UserMatchHistory, UserStats
    organizer, tournament, _ = _world(8, slug='stats8')
    _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    slug = tournament.game.slug
    m1 = _match(tournament, 1, 1)
    p1, p2 = m1.participant1_id, m1.participant2_id
    stat = lambda uid: UserStats.objects.get(user_id=uid, game_slug=slug)

    with django_capture_on_commit_callbacks(execute=True):
        _win(tournament, organizer, m1, side=1)
    assert (stat(p1).matches_played, stat(p1).matches_won, stat(p2).matches_won) == (1, 1, 0)
    assert UserMatchHistory.objects.filter(match=m1).count() == 2
    assert UserMatchHistory.objects.get(match=m1, user_id=p1).score_summary == '2-0'

    with django_capture_on_commit_callbacks(execute=True):  # correction: the other player won
        _win(tournament, organizer, m1, side=2)
    assert (stat(p1).matches_played, stat(p1).matches_won, stat(p1).matches_lost) == (1, 0, 1)
    assert (stat(p2).matches_played, stat(p2).matches_won) == (1, 1)
    assert UserMatchHistory.objects.filter(match=m1).count() == 2  # replaced, not added
    assert float(stat(p2).win_rate) == 100.0

    with django_capture_on_commit_callbacks(execute=True):  # a plain re-save changes nothing
        m1.refresh_from_db(); m1.save()
    assert (stat(p2).matches_played, stat(p2).matches_won) == (1, 1)


@pytest.mark.django_db
def test_match_completed_handler_reads_solo_matches_and_projects_once(django_capture_on_commit_callbacks):
    from apps.core.events.events import MatchCompletedEvent
    from apps.leaderboards.event_handlers import handle_match_completed_for_stats
    from apps.leaderboards.models import UserMatchHistory, UserStats
    organizer, tournament, _ = _world(8, slug='hand8')
    _import_all(tournament, organizer, cs.make_draw(tournament, organizer))
    m1 = _match(tournament, 1, 1)
    with django_capture_on_commit_callbacks(execute=True):
        _win(tournament, organizer, m1)
    m1.refresh_from_db()
    for _ in range(2):  # the event path and the save path agree, however often either runs
        handle_match_completed_for_stats(MatchCompletedEvent(data={'match_id': m1.id, 'winner_id': m1.winner_id}))
    assert UserMatchHistory.objects.filter(match=m1).count() == 2
    assert UserStats.objects.get(user_id=m1.winner_id, game_slug=tournament.game.slug).matches_won == 1


# ---------------------------------------------------------------- the in-game bracket from a screenshot

def test_screenshot_names_find_their_players_and_nothing_is_taken_on_trust():
    from apps.tournaments.services.bracket_screenshot import shape
    names = {1: 'Imran', 2: 'speedo', 3: 'Rafi Khan', 4: 'Tayeb Islam'}
    aliases = {1: ['Imran', 'IMRAN_GG'], 2: ['speedo'], 3: ['Rafi Khan'], 4: ['Tayeb Islam', 'xX_T_Xx']}
    read = shape({'matches': [
        {'round': 2, 'player1': 'imran gg', 'player2': 'Rafi Khan', 'score1': 2, 'score2': 2, 'penalties1': 4, 'penalties2': 3},
        {'round': 1, 'player1': 'IMRAN_GG', 'player2': 'speed0', 'score1': 3, 'score2': 1, 'penalties1': 9, 'penalties2': 8},
        {'round': 1, 'player1': 'Rafi Khan', 'player2': 'ProKiller', 'score1': '5', 'score2': None}, 'junk']}, names, aliases)
    assert read['pairs'] == [[1, 2], [3, 4]] and not read['unknown']  # ProKiller must be the one player left
    assert [(r['a'], r['b'], r['score'], r['pens']) for r in read['results']] == [(1, 2, [3, 1], [None, None]), (1, 3, [2, 2], [4, 3])]
    two_strangers = {'matches': [{'round': 1, 'player1': 'ProKiller', 'player2': 'Zed'}, {'round': 1, 'player1': 'Imran', 'player2': 'speedo'}]}
    assert shape(two_strangers, names, aliases)['pairs'] == [[None, None], [1, 2]] and shape(two_strangers, names, aliases)['unknown'] == ['ProKiller', 'Zed']
    assert shape('no', names, aliases) == {'pairs': [], 'results': [], 'unknown': []}


@pytest.mark.django_db
def test_one_screenshot_fills_the_pairs_and_then_every_result(client, monkeypatch):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from apps.tournaments.services import bracket_screenshot
    organizer, tournament, _ = _world(4, 4, slug='shot-cup')
    draw = cs.make_draw(tournament, organizer)
    (a, b, c, d), name = draw.pools['A'], cs.names(draw)
    seen = [{'round': 1, 'player1': name[a], 'player2': name[c], 'score1': 2, 'score2': 0},
            {'round': 1, 'player1': name[b], 'player2': name[d], 'score1': 1, 'score2': 1, 'penalties1': 3, 'penalties2': 4},
            {'round': 2, 'player1': name[d], 'player2': name[a], 'score1': 0, 'score2': 5}]
    monkeypatch.setattr(bracket_screenshot, 'call_gemini_vision_json', lambda *args: {'matches': seen})
    client.force_login(organizer)
    url = reverse('toc:competition', kwargs={'slug': tournament.slug})
    picture = lambda: SimpleUploadedFile('bracket.png', b'png', content_type='image/png')
    read = client.post(url, {'step': 'read', 'block': 'A', 'screenshot': picture()}).json()
    assert read['pairs'] == [[a, c], [b, d]] and not read['unknown']
    assert client.post(url, {'step': 'read', 'block': 'A'}).status_code == 400

    cs.import_pairs(tournament, organizer, 'A', read['pairs'])
    rows = read['results']
    form = {'step': 'results', 'block': 'A', **{key: [row[key] for row in rows] for key in 'ab'}}
    form |= {key: ['' if row[part][i] is None else row[part][i] for row in rows] for key, part, i in (('s1', 'score', 0), ('s2', 'score', 1), ('p1', 'pens', 0), ('p2', 'pens', 1))}
    assert client.post(url, form).status_code == 302
    assert _match(tournament, 1, 2).winner_id == d and _match(tournament, 1, 2).lobby_info['result']['penalties'] == [3, 4]
    final = _match(tournament, 2, 1)
    assert final.winner_id == a and {final.participant1_score, final.participant2_score} == {5, 0}
    assert b'already has a result' in client.post(url, form).content  # sending it twice changes nothing
