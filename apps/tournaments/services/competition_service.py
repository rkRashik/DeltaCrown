"""Community competition operations (CL-03, ADR-017): native Custom Tournament pools and hybrid finals.

The whole competition is one single-elimination bracket. Its first ``log2(pool_size)`` rounds are the
pools (each pool is a subtree, played in game as a 4- or 8-player Custom Tournament); the remaining
rounds are the final stage, played as an OwnLobby Friend Match or another Custom Tournament.

OwnLobby never invents the in-game pairings of an external block: the bracket is built only after the
organizer imports every pool's actual first-round pairs, and an external final stage takes its pairs
the same way before results can be entered. Results go through ``TOCMatchesService`` so advancement,
correction blocking, completion, history and stats stay the platform's own.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import secrets
import string

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.tournaments.models import Match, Registration, Tournament
from apps.tournaments.models.competition import ROOM_LIFETIME, ExternalRoom, PoolDraw

ALGORITHM = 'cl-pools-v1'  # contiguous chunks of a seeded shuffle of the roster ordered by registration id
FRIEND, CUSTOM = 'friend_match', 'custom_tournament'
FINAL = 'FINAL'
EVIDENCE = ('off', 'optional', 'required')
WARN_BEFORE = 24  # hours before a room expires when organizers see a warning


class CompetitionError(Exception):
    pass


# ---------------------------------------------------------------- configuration

def get_config(tournament: Tournament) -> dict:
    raw = (tournament.config or {}).get('competition') or {}
    return {
        'enabled': bool(raw),
        'pool_size': raw.get('pool_size') if raw.get('pool_size') in (4, 8) else 8,
        'final_ops': raw.get('final_ops') if raw.get('final_ops') in (FRIEND, CUSTOM) else FRIEND,
        'lobby': bool(raw.get('lobby', False)),
        'evidence': raw.get('evidence') if raw.get('evidence') in EVIDENCE else 'optional',
        'third_place': bool((tournament.config or {}).get('third_place_match_enabled')),
    }


@transaction.atomic
def set_config(tournament: Tournament, *, pool_size: int, final_ops: str, lobby: bool, evidence: str,
               third_place: bool = False) -> dict:
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    if pool_size not in (4, 8):
        raise CompetitionError('Custom Tournaments have 4 or 8 players.')
    if final_ops not in (FRIEND, CUSTOM) or evidence not in EVIDENCE:
        raise CompetitionError('Unknown option.')
    current = get_config(tournament)
    if active_draw(tournament) and (pool_size != current['pool_size'] or final_ops != current['final_ops']):
        raise CompetitionError('The draw is made. Reset it before changing pools or the final stage.')
    config = dict(tournament.config or {})
    config['competition'] = {'pool_size': pool_size, 'final_ops': final_ops, 'lobby': bool(lobby), 'evidence': evidence}
    if not has_bracket(tournament):  # the existing bronze match setting, read when the bracket is built
        config['third_place_match_enabled'] = bool(third_place)
    tournament.config = config
    tournament.save(update_fields=['config'])
    return get_config(tournament)


def is_external_competition(tournament: Tournament) -> bool:
    return get_config(tournament)['enabled']


def lobby_enabled(tournament: Tournament) -> bool:
    """Whether players use the OwnLobby match room (check-in, their own result reports)."""
    config = get_config(tournament)
    return not config['enabled'] or config['lobby']


def pool_labels(count: int) -> list[str]:
    return list(string.ascii_uppercase[:count])


def layout(tournament: Tournament, players: int) -> dict:
    """Pools, rounds and stages for ``players`` confirmed entries, or a clear reason it can't work."""
    config = get_config(tournament)
    size = config['pool_size']
    pools, extra = divmod(players, size)
    if players < size or extra:
        raise CompetitionError(f'Pools need full groups of {size}: {players} confirmed players. '
                               f'Confirm {size - extra if players >= size else size - players} more, or use pools of a different size.')
    if pools & (pools - 1):
        raise CompetitionError(f'{pools} pools cannot meet in a knockout final. Use 1, 2, 4 or 8 pools '
                               f'({size}, {2 * size}, {4 * size} or {8 * size} players).')
    if config['final_ops'] == CUSTOM and pools not in (1, 4, 8):
        raise CompetitionError('A Custom Tournament final needs 4 or 8 pool winners. Use a Friend Match final.')
    pool_rounds = int(math.log2(size))
    total_rounds = int(math.log2(players))
    return {'pools': pool_labels(pools), 'pool_size': size, 'pool_rounds': pool_rounds,
            'total_rounds': total_rounds, 'final_rounds': total_rounds - pool_rounds, 'final_ops': config['final_ops']}


# ---------------------------------------------------------------- draw

def active_draw(tournament: Tournament) -> PoolDraw | None:
    return tournament.pool_draws.filter(reset_at__isnull=True).first()


def confirmed_roster(tournament: Tournament) -> list[dict]:
    from apps.tournaments.services.bracket_service import BracketService
    roster = BracketService._get_confirmed_participants(tournament)
    return sorted(({'id': p['id'], 'name': p['name'], 'registration_id': p['registration_id']} for p in roster),
                  key=lambda p: p['registration_id'])


def roster_hash(roster: list[dict]) -> str:
    return hashlib.sha256(json.dumps([[p['registration_id'], p['id']] for p in roster]).encode()).hexdigest()


def allocate(roster: list[dict], seed: str, size: int) -> dict:
    """Deterministic for (roster, seed): anyone can re-run it from the stored draw and get the same pools."""
    ids = [p['id'] for p in roster]
    random.Random(seed).shuffle(ids)  # local RNG: never touches the global random state
    return {label: ids[i * size:(i + 1) * size] for i, label in enumerate(pool_labels(len(ids) // size))}


def has_bracket(tournament: Tournament) -> bool:
    from apps.brackets.models import Bracket
    return Bracket.objects.filter(tournament=tournament).exists()


@transaction.atomic
def make_draw(tournament: Tournament, actor, seed: str = '') -> PoolDraw:
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    if active_draw(tournament):
        raise CompetitionError('The draw is already made.')
    if has_bracket(tournament):
        raise CompetitionError('This tournament already has a bracket.')
    roster = confirmed_roster(tournament)
    plan = layout(tournament, len(roster))
    seed = seed or secrets.token_hex(16)
    return PoolDraw.objects.create(
        tournament=tournament, seed=seed, algorithm=ALGORITHM, pool_size=plan['pool_size'], roster=roster,
        roster_hash=roster_hash(roster), pools=allocate(roster, seed, plan['pool_size']), drawn_by=actor,
    )


@transaction.atomic
def reset_draw(tournament: Tournament, actor, reason: str) -> None:
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    draw = active_draw(tournament)
    if not draw:
        raise CompetitionError('There is no draw to reset.')
    if has_bracket(tournament):
        raise CompetitionError('The bracket is built. A draw can only be reset before that.')
    if not (reason or '').strip():
        raise CompetitionError('Say why the draw is reset (kept in the audit record).')
    draw.reset_at, draw.reset_by, draw.reset_reason = timezone.now(), actor, reason.strip()[:200]
    draw.save(update_fields=['reset_at', 'reset_by', 'reset_reason'])


# ---------------------------------------------------------------- blocks and pairings

def names(draw: PoolDraw) -> dict:
    return {p['id']: p['name'] for p in draw.roster}


def _clean_pairs(members: list, pairs) -> list[list]:
    members = list(members)
    flat = [p for pair in pairs for p in pair]
    if any(len(pair) != 2 for pair in pairs) or sorted(flat) != sorted(members) or len(set(flat)) != len(flat):
        raise CompetitionError('Every player must appear in exactly one pair, and only players of this block.')
    return [list(pair) for pair in pairs]


def bracket_nodes(tournament: Tournament):
    from apps.brackets.models import BracketNode
    return BracketNode.objects.filter(bracket__tournament=tournament, bracket_type='main').select_related('match')


def block_nodes(tournament: Tournament, draw: PoolDraw, block: str, round_number: int | None = None):
    """Bracket nodes of a pool (its subtree) or of the final stage, optionally one round."""
    size = draw.pool_size
    pool_rounds = int(math.log2(size))
    nodes = bracket_nodes(tournament)
    if block == FINAL:
        nodes = nodes.filter(round_number__gt=pool_rounds)
    else:
        index = list(draw.pools).index(block)
        from django.db.models import Q
        q = Q()
        for r in range(1, pool_rounds + 1):
            per_pool = size // 2 ** r
            q |= Q(round_number=r, match_number_in_round__gt=index * per_pool, match_number_in_round__lte=(index + 1) * per_pool)
        nodes = nodes.filter(q)
    if round_number is not None:
        nodes = nodes.filter(round_number=round_number)
    return nodes.order_by('round_number', 'match_number_in_round')


def block_of_match(tournament: Tournament, draw: PoolDraw, match: Match) -> str:
    if isinstance(match.lobby_info, dict) and match.lobby_info.get('third_place_match'):
        return FINAL if len(draw.pools) > 1 else next(iter(draw.pools))
    pool_rounds = int(math.log2(draw.pool_size))
    if match.round_number > pool_rounds:
        return FINAL
    per_pool = draw.pool_size // 2 ** match.round_number
    return list(draw.pools)[(match.match_number - 1) // per_pool]


def final_is_external(tournament: Tournament, draw: PoolDraw) -> bool:
    return get_config(tournament)['final_ops'] == CUSTOM and len(draw.pools) > 1


def final_entrants(tournament: Tournament, draw: PoolDraw) -> list:
    """Pool winners who reached the final stage (its first round)."""
    pool_rounds = int(math.log2(draw.pool_size))
    nodes = block_nodes(tournament, draw, FINAL, pool_rounds + 1)
    return [pid for n in nodes for pid in (n.participant1_id, n.participant2_id) if pid]


def awaiting_pairs(tournament: Tournament, draw: PoolDraw, block: str) -> bool:
    """True while an external block's real in-game pairs are not imported yet."""
    if block == FINAL:
        return final_is_external(tournament, draw) and FINAL not in (draw.pairings or {})
    return block not in (draw.pairings or {})


@transaction.atomic
def import_pairs(tournament: Tournament, actor, block: str, pairs) -> PoolDraw:
    """Record a block's actual in-game first-round pairs; builds the bracket once every pool has them."""
    from apps.tournaments.models.bracket_edit_log import BracketEditLog
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    draw = active_draw(tournament)
    if not draw:
        raise CompetitionError('Make the draw first.')
    draw = PoolDraw.objects.select_for_update().get(pk=draw.pk)
    pairings = dict(draw.pairings or {})
    if block == FINAL:
        if not final_is_external(tournament, draw):
            raise CompetitionError('The final stage is an OwnLobby Friend Match: OwnLobby sets its pairs.')
        entrants = final_entrants(tournament, draw)
        if len(entrants) != len(draw.pools):
            raise CompetitionError('Wait until every pool has a winner.')
        pairs = _clean_pairs(entrants, pairs)
        first_round = int(math.log2(draw.pool_size)) + 1
        nodes = list(block_nodes(tournament, draw, FINAL, first_round).select_for_update(of=('self',)))
        if any(n.match and n.match.state not in (Match.SCHEDULED,) for n in nodes):
            raise CompetitionError('A final-stage match has started; its pairs can no longer change.')
        _place_pairs(nodes, pairs, names(draw), actor, BracketEditLog)
    else:
        if block not in draw.pools:
            raise CompetitionError('Unknown pool.')
        pairs = _clean_pairs(draw.pools[block], pairs)
        if has_bracket(tournament):
            nodes = list(block_nodes(tournament, draw, block, 1).select_for_update(of=('self',)))
            if any(n.match and n.match.state != Match.SCHEDULED for n in nodes):
                raise CompetitionError('A match in this pool has started; its pairs can no longer change.')
            _place_pairs(nodes, pairs, names(draw), actor, BracketEditLog)
    pairings[block] = pairs
    draw.pairings = pairings
    draw.save(update_fields=['pairings'])
    if block != FINAL and not has_bracket(tournament) and all(b in pairings for b in draw.pools):
        build_bracket(tournament, draw)
    return draw


def _place_pairs(nodes, pairs, name_of, actor, log_model):
    """Put ``pairs`` into ``nodes`` in order (their scheduled matches follow), with an audit log entry."""
    old = [[n.participant1_id, n.participant2_id] for n in nodes]
    for node, (a, b) in zip(nodes, pairs):
        node.participant1_id, node.participant1_name = a, name_of.get(a, '')
        node.participant2_id, node.participant2_name = b, name_of.get(b, '')
        node.save(update_fields=['participant1_id', 'participant1_name', 'participant2_id', 'participant2_name'])
        if node.match_id:
            Match.objects.filter(pk=node.match_id, state=Match.SCHEDULED).update(
                participant1_id=a, participant1_name=name_of.get(a, ''), participant2_id=b, participant2_name=name_of.get(b, ''))
    log_model.objects.create(operation='swap', match_ids=[n.match_id for n in nodes if n.match_id],
                             participant_ids=[p for pair in pairs for p in pair],
                             old_data={'pairs': old}, new_data={'pairs': pairs, 'source': 'in-game import'},
                             user_id=getattr(actor, 'id', None))


def build_bracket(tournament: Tournament, draw: PoolDraw):
    """One bracket whose round-1 node m holds the m-th imported pair (pools in label order)."""
    from apps.tournaments.services.bracket_service import BracketService
    by_id = {p['id']: p for p in draw.roster}
    pairs = [pair for block in draw.pools for pair in draw.pairings[block]]
    total = 2 * len(pairs)
    slots = [None] * total
    # Give pair m the two seeds the generator puts in round-1 match m.
    order = BracketService._bracket_order(total)
    for m, (a, b) in enumerate(pairs):
        slots[order[2 * m] - 1], slots[order[2 * m + 1] - 1] = a, b
    participants = [{'id': pid, 'name': by_id[pid]['name'], 'seed': i, 'registration_id': by_id[pid]['registration_id']}
                    for i, pid in enumerate(slots, start=1)]
    try:
        bracket = BracketService.generate_bracket(tournament.id, bracket_format='single-elimination',
                                                  seeding_method='manual', participants=participants)
    except ValidationError as exc:
        raise CompetitionError(' '.join(exc.messages))
    BracketService.create_matches_from_bracket(bracket)
    return bracket


# ---------------------------------------------------------------- rooms

def room_state(room: ExternalRoom | None, now=None) -> str:
    """'unset' | 'ready' | 'expiring' | 'expired', for the 168-hour in-game schedule."""
    if not room or not room.game_tournament_id or not room.opened_at:
        return 'unset'
    now = now or timezone.now()
    if now >= room.expires_at:
        return 'expired'
    return 'expiring' if (room.expires_at - now).total_seconds() < WARN_BEFORE * 3600 else 'ready'


@transaction.atomic
def save_room(tournament: Tournament, actor, block: str, *, game_tournament_id: str, password: str = '',
              opened_at=None, game_settings: dict | None = None) -> ExternalRoom:
    draw = active_draw(tournament)
    if not draw or (block != FINAL and block not in draw.pools) or (block == FINAL and not final_is_external(tournament, draw)):
        raise CompetitionError('Unknown in-game tournament.')
    game_tournament_id, password = (game_tournament_id or '').strip(), (password or '').strip()
    if len(game_tournament_id) > 32:
        raise CompetitionError('Tournament ID is too long.')
    if password and not (password.isdigit() and len(password) <= 8):
        raise CompetitionError('The in-game password is up to 8 digits.')
    room, _ = ExternalRoom.objects.select_for_update().get_or_create(tournament=tournament, block=block)
    room.game_tournament_id, room.password = game_tournament_id, password
    room.opened_at = opened_at or room.opened_at or (timezone.now() if game_tournament_id else None)
    if game_settings is not None:
        room.game_settings = game_settings
    room.updated_by = actor
    room.save()
    return room


def can_see_room(tournament: Tournament, user, block: str, draw: PoolDraw | None = None) -> bool:
    """Participants of that block and tournament staff only."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if is_staff(tournament, user):
        return True
    draw = draw or active_draw(tournament)
    if not draw:
        return False
    mine = participant_id(tournament, user)
    if mine is None:
        return False
    if block == FINAL:
        return mine in final_entrants(tournament, draw)
    return mine in draw.pools.get(block, [])


def is_staff(tournament: Tournament, user) -> bool:
    from apps.tournaments.views.toc import TOCView
    return bool(getattr(user, 'is_authenticated', False)) and TOCView().check_permission(tournament, user)


def participant_id(tournament: Tournament, user):
    reg = Registration.objects.filter(Q(user=user) | Q(partner=user), tournament=tournament,
                                      status=Registration.CONFIRMED, is_deleted=False).only('user_id', 'team_id').first()
    if not reg:
        return None
    return reg.team_id or reg.user_id


# ---------------------------------------------------------------- results

def record_result(tournament: Tournament, actor, match: Match, *, kind: str, score1: int = 0, score2: int = 0,
                  winner_side: int | None = None, pens: tuple | None = None, evidence=None) -> Match:
    """Organizer result: 'score' (level score needs the penalties winner), 'walkover' or 'dq' of a side."""
    from apps.tournaments.api.toc.matches_service import TOCMatchesService
    draw = active_draw(tournament)
    if draw and match.bracket_id and awaiting_pairs(tournament, draw, block_of_match(tournament, draw, match)):
        raise CompetitionError('Import the in-game pairs for this stage first.')
    if not (match.participant1_id and match.participant2_id):
        raise CompetitionError('This match is waiting for both players.')
    evidence_mode = get_config(tournament)['evidence']
    if evidence is not None:
        _attach_evidence(match, actor, evidence)
    elif evidence_mode == 'required' and kind == 'score' and not _has_evidence(match):
        raise CompetitionError('Add a result screenshot (required for this tournament).')
    try:
        if kind == 'score':
            if score1 < 0 or score2 < 0:
                raise CompetitionError('Scores cannot be negative.')
            if score1 == score2 and winner_side not in (1, 2):
                raise CompetitionError('Level score: pick who won on penalties.')
            TOCMatchesService.submit_score(match.id, tournament, p1_score=score1, p2_score=score2, user_id=actor.id,
                                           winner_side=winner_side if score1 == score2 else None)
            note = {'decided_by': 'penalties', 'penalties': list(pens) if pens else None} if score1 == score2 else {'decided_by': 'score'}
        elif kind in ('walkover', 'dq'):
            if winner_side not in (1, 2):
                raise CompetitionError('Pick who gets the win.')
            loser = match.participant1_id if winner_side == 2 else match.participant2_id
            TOCMatchesService.forfeit_match(match.id, tournament, forfeiter_id=loser, user_id=actor.id)
            note = {'decided_by': 'disqualification' if kind == 'dq' else 'walkover'}
        else:
            raise CompetitionError('Unknown result type.')
    except (ValueError, ValidationError) as exc:
        message = ' '.join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
        raise CompetitionError(message)
    match.refresh_from_db()
    info = match.lobby_info if isinstance(match.lobby_info, dict) else {}
    info['result'] = {**note, 'by': actor.username, 'at': timezone.now().isoformat()}
    Match.objects.filter(pk=match.pk).update(lobby_info=info)  # metadata only: no state change, no signal rerun
    match.lobby_info = info
    return match


def record_results(tournament: Tournament, actor, block: str, rows, evidence=None) -> int:
    """Several results of one in-game bracket, first round first: each saved match can open the next one.

    ``rows``: [(player id, player id, score, score, pens, pens)]. Matches that already have a result are left alone.
    """
    draw = active_draw(tournament)
    if not draw:
        raise CompetitionError('Make the draw first.')
    name_of, saved = names(draw), 0
    needs_picture = evidence is not None and get_config(tournament)['evidence'] == 'required'
    for a, b, s1, s2, p1, p2 in rows:
        match = next((n.match for n in block_nodes(tournament, draw, block) if n.match_id and {n.match.participant1_id, n.match.participant2_id} == {a, b}), None)
        label = f'{name_of.get(a, "?")} v {name_of.get(b, "?")}'
        try:
            if match is None:
                raise CompetitionError('these two do not meet in this bracket. Check the result before it.')
            if match.state in (Match.COMPLETED, Match.FORFEIT):
                continue
            if match.participant1_id != a:
                s1, s2, p1, p2 = s2, s1, p2, p1
            if s1 is None or s2 is None:
                raise CompetitionError('enter both scores.')
            level = s1 == s2
            if level and (p1 is None or p2 is None or p1 == p2):
                raise CompetitionError('level score, so enter the penalty score (it cannot be level).')
            if needs_picture:
                evidence.seek(0)
            record_result(tournament, actor, match, kind='score', score1=s1, score2=s2, winner_side=(1 if p1 > p2 else 2) if level else None,
                          pens=(p1, p2) if level else None, evidence=evidence if needs_picture else None)
        except CompetitionError as exc:
            before = f'{saved} saved. ' if saved else ''
            raise CompetitionError(f'{before}{label}: {exc}')
        saved += 1
    return saved


def _has_evidence(match: Match) -> bool:
    from apps.tournaments.models.match_operations import MatchMedia
    return MatchMedia.objects.filter(match=match, media_type='screenshot').exists()


def _attach_evidence(match: Match, actor, upload):
    from apps.common.validators import validate_image_upload
    from apps.tournaments.models.match_operations import MatchMedia
    try:
        validate_image_upload(upload)
    except ValidationError as exc:
        raise CompetitionError(' '.join(exc.messages))
    MatchMedia.objects.create(match=match, uploaded_by_id=actor.id, media_type='screenshot', file=upload,
                              description='Result screenshot', is_evidence=True)


# ---------------------------------------------------------------- read models for pages

def board(tournament: Tournament) -> dict:
    """Everything the organizer and player pages show, in one pass."""
    draw = active_draw(tournament)
    config = get_config(tournament)
    out = {'config': config, 'draw': draw, 'blocks': [], 'bracket': has_bracket(tournament)}
    if not draw:
        return out
    from apps.brackets.models import BracketNode
    name_of = names(draw)
    rooms = {r.block: r for r in tournament.external_rooms.all()}
    matches = {n.match_id: n.match for n in bracket_nodes(tournament) if n.match_id}
    blocks = list(draw.pools) + ([FINAL] if len(draw.pools) > 1 else [])
    total_rounds = int(math.log2(len(draw.roster)))
    bronze = BracketNode.objects.filter(bracket__tournament=tournament, bracket_type=BracketNode.THIRD_PLACE,
                                        match__isnull=False).select_related('match').first()
    for block in blocks:
        nodes = list(block_nodes(tournament, draw, block)) if out['bracket'] else []
        external = block != FINAL or final_is_external(tournament, draw)
        members = final_entrants(tournament, draw) if block == FINAL and out['bracket'] else draw.pools.get(block, [])
        pairs = (draw.pairings or {}).get(block, [])
        full = len(members) == (len(draw.pools) if block == FINAL else draw.pool_size)
        out['blocks'].append({
            'key': block,
            'label': 'Final stage' if block == FINAL else f'Pool {block}',
            'external': external,
            'players': [{'id': pid, 'name': name_of.get(pid, '?')} for pid in members],
            'pairs': [[{'id': a, 'name': name_of.get(a, '?')}, {'id': b, 'name': name_of.get(b, '?')}] for a, b in pairs],
            # one pair picker row per in-game first-round match, prefilled with what is saved
            'slots': [{'i': i, 'a': pairs[i][0] if i < len(pairs) else None, 'b': pairs[i][1] if i < len(pairs) else None}
                      for i in range(len(members) // 2)] if external and full else [],
            'awaiting_pairs': external and awaiting_pairs(tournament, draw, block),
            'room': rooms.get(block),
            'room_state': room_state(rooms.get(block)) if external else 'n/a',
            'rounds': _rounds([matches[n.match_id] for n in nodes if n.match_id in matches], total_rounds,
                              bronze.match if bronze and block == blocks[-1] else None,
                              pool_final=int(math.log2(draw.pool_size)) if block != FINAL and len(draw.pools) > 1 else None),
            'open_matches': any(matches[n.match_id].state not in (Match.COMPLETED, Match.FORFEIT) for n in nodes if n.match_id in matches),
            'started': any(matches[n.match_id].state != Match.SCHEDULED for n in nodes if n.match_id in matches),
        })
    return out


def _rounds(matches: list, total_rounds: int, bronze=None, pool_final: int | None = None) -> list[dict]:
    rounds = {}
    for match in matches:
        rounds.setdefault(match.round_number, []).append(match)
    names_by_depth = {0: 'Final', 1: 'Semi-finals', 2: 'Quarter-finals'}
    def label(n):  # inside a pool, rounds are the pool's own; the stage names belong to the whole event
        if pool_final:
            return 'Pool final' if n == pool_final else f'Round {n}'
        return names_by_depth.get(total_rounds - n, f'Round {n}')
    out = [{'label': label(n), 'matches': ms} for n, ms in sorted(rounds.items())]
    if bronze:
        out.append({'label': 'Third place', 'matches': [bronze]})
    return out
