"""Presentation model for the public tournament page (templates/tournaments/detailPages).

The view gathers facts; this module turns them into what the page shows: one tone and one symbol per match state,
the day strip, the stage road, tables with qualification zones and form, the podium, the key rules and the wording
for each kind of game. Templates read ``dx`` and keep no decision logic.

Tones carry meaning only: live = red, ok = green (open / good), accent = gold (your move), warn = amber (waiting),
done = grey (finished), idle = grey (not yet).
"""
import hashlib
import re
import logging

from collections import Counter, defaultdict
from datetime import datetime

from django.urls import reverse
from django.utils import timezone

from apps.tournaments.services.match_read_model import shootout_score

logger = logging.getLogger(__name__)

_RULE_WORDS = {
    'head_to_head': 'head-to-head results', 'h2h': 'head-to-head results',
    'goal_difference': 'goal difference', 'score_difference': 'goal difference',
    'goals_for': 'goals scored', 'goals_scored': 'goals scored', 'score_for': 'goals scored',
    'wins': 'wins', 'round_diff': 'round difference', 'round_difference': 'round difference',
    'rounds_won': 'rounds won', 'matches_won': 'wins', 'total_kills': 'kills', 'kda_ratio': 'KDA',
    'placement_points': 'placement points', 'total_points': 'total points', 'total_score': 'total score',
}


def tiebreak_note(tournament):
    """"Level on points are ranked by A, B and C, in that order", from the rules this game really uses."""
    from apps.tournaments.services.group_stage_service import GroupStageService
    try:
        rules = GroupStageService.rules_for(tournament.game.slug)
    except Exception:
        return ''
    words = []
    for rule in rules[1:]:
        word = _RULE_WORDS.get(rule)
        if word and word not in words:
            words.append(word)
    if not words:
        return ''
    listed = words[0] if len(words) == 1 else ', '.join(words[:-1]) + ', and ' + words[-1]
    return f'Teams or players level on points are ranked by {listed}, in that order.'


KIND_TERMS = {
    'sport': {'matches': 'Fixtures', 'table': 'Table', 'start': 'Kick-off', 'diff': 'GD', 'done': 'FT'},
    'fps': {'matches': 'Matches', 'table': 'Standings', 'start': 'Start', 'diff': 'Maps', 'done': 'Final'},
    'moba': {'matches': 'Matches', 'table': 'Standings', 'start': 'Start', 'diff': 'Games', 'done': 'Final'},
    'br': {'matches': 'Lobbies', 'table': 'Standings', 'start': 'Drop', 'diff': 'Kills', 'done': 'Done'},
    'vs': {'matches': 'Matches', 'table': 'Standings', 'start': 'Start', 'diff': 'Diff', 'done': 'Final'},
}
LIVE_STATES = {'live'}
OPEN_STATES = {'ready', 'check_in'}
WAIT_STATES = {'pending_result', 'disputed'}
DONE_STATES = {'completed', 'forfeit'}
SCORE_STATES = LIVE_STATES | WAIT_STATES | DONE_STATES
ROUND_SHORT = {
    'final': 'Final', 'grand final': 'Grand final', 'semi final': 'SF', 'semi-final': 'SF', 'semi finals': 'SF',
    'semi-finals': 'SF', 'quarter final': 'QF', 'quarter-final': 'QF', 'quarter finals': 'QF',
    'quarter-finals': 'QF', 'round of 16': 'R16', 'round of 32': 'R32', 'third place': '3rd place',
}
ROAD_SHORT = {'Playoff Round': 'Playoffs', 'Quarter-finals': 'QF', 'Semi-finals': 'SF', 'Round of 16': 'R16',
              'Round of 32': 'R32', 'Upper bracket': 'Upper', 'Lower bracket': 'Lower', 'Grand final': 'GF', 'Swiss rounds': 'Swiss'}
ROUND_FULL = {'SF': 'Semi-finals', 'QF': 'Quarter-finals', 'R16': 'Round of 16', 'R32': 'Round of 32'}


def game_kind(game):
    from apps.tournaments.views.live import _detect_game_family
    family = _detect_game_family(game)
    if family == 'br':
        return 'br'
    if family == 'efootball':
        return 'sport'
    category = str(getattr(game, 'category', '') or '').upper()
    return {'FPS': 'fps', 'MOBA': 'moba'}.get(category, 'vs')


def tournament_kind(tournament):
    """The battle royale format is a lobby event whatever the game (TA-15); otherwise the game decides,
    since BR games also run as round robin and other formats."""
    if getattr(tournament, 'format', '') == 'battle_royale':
        return 'br'
    return game_kind(tournament.game)


def _local(dt):
    if not dt:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except ValueError:
            return None
    return timezone.localtime(dt) if timezone.is_aware(dt) else dt


def _round_short(label):
    text = str(label or '').strip()
    return ROUND_SHORT.get(text.lower(), text)


def _stage_short(m, fmt, kind):
    if kind == 'br':
        session = (m.get('lobby_info') or {}).get('session_number') or m.get('round_number')
        return f'Lobby {session}' if session else 'Lobby'
    group = str(m.get('group_name') or '').strip()
    if group:
        return 'Grp ' + group.replace('Group ', '').strip()
    if fmt == 'round_robin':
        return f"MD {m.get('round_number') or 1}"
    label = m.get('round_label') or m.get('stage_label') or ''
    return _round_short(label) or f"R{m.get('round_number') or 1}"


def _identity_keys(tournament):
    is_team = str(getattr(tournament, 'participation_type', '') or '').lower() == 'team'
    return is_team, ('team-' if is_team else 'user-')


def _apply_identities(tournament, context):
    """One name and one image per participant on every panel (fixtures, tables, bracket, players)."""
    from apps.tournaments.services.participant_identity import ParticipantIdentityService

    is_team, prefix = _identity_keys(tournament)
    matches = context.get('matches') or []
    rows = context.get('standings_primary') or []
    ids = set()
    for m in matches:
        ids.update(x for x in (m.get('team1_id'), m.get('team2_id')) if x)
        ids.update(int(r['participant_id']) for r in m.get('br_results') or [] if r.get('participant_id'))
    for r in rows:
        pid = str(r.get('participant_id') or '')
        if pid.startswith(prefix) and pid[len(prefix):].isdigit():
            ids.add(int(pid[len(prefix):]))
    for p in context.get('participants') or []:
        if p.get('id'):
            ids.add(p['id'])
    try:
        idents = ParticipantIdentityService.for_match_participants(tournament, ids)
    except Exception:
        idents = {}

    def name_of(pid, fallback):
        ident = idents.get(pid) if pid else None
        return (ident or {}).get('name') or fallback

    def image_of(pid, fallback):
        ident = idents.get(pid) if pid else None
        return (ident or {}).get('logo_url') or (ident or {}).get('avatar_url') or fallback or ''

    for m in matches:
        for side in ('1', '2'):
            pid = m.get(f'team{side}_id')
            if pid:
                m[f'team{side}_name'] = name_of(pid, m.get(f'team{side}_name'))
                m[f'team{side}_logo_url'] = image_of(pid, m.get(f'team{side}_logo_url'))
        placed = sorted((r for r in m.get('br_results') or [] if r.get('participant_id')), key=lambda r: int(r.get('placement') or 99))
        m['lobby_top'] = [{'name': name_of(int(r['participant_id']), 'Squad'), 'image': image_of(int(r['participant_id']), ''),
                           'kills': int(r.get('kills') or 0)} for r in placed[:2]]
    for r in rows:
        pid = str(r.get('participant_id') or '')
        key = int(pid[len(prefix):]) if pid.startswith(prefix) and pid[len(prefix):].isdigit() else None
        r['name'] = name_of(key, r.get('name'))
        r['logo_url'] = image_of(key, r.get('logo_url'))
        r['pid'] = key
    for p in context.get('participants') or []:
        p['name'] = name_of(p.get('id'), p.get('name'))
        p['image'] = image_of(p.get('id'), p.get('logo') or p.get('avatar'))


def _match_view(m, *, slug, fmt, kind, terms, viewer_ids, now, today, time_fmt):
    state = str(m.get('state') or '').lower()
    at = _local(m.get('starts_at'))
    me1, me2 = m.get('team1_id') in viewer_ids, m.get('team2_id') in viewer_ids
    mine = me1 or me2
    time_txt = at.strftime('%H:%M') if (at and time_fmt == '24h') else (at.strftime('%I:%M %p').lstrip('0') if at else 'TBA')
    tone, icon, short, note = 'idle', 'clock', time_txt, ''
    if state in LIVE_STATES:
        tone, icon, short = 'live', 'radio', 'Live'
    elif state in OPEN_STATES:
        tone, icon = 'ok', 'door-open'
        note = 'Your room is open' if mine else ''
    elif state == 'pending_result':
        tone, icon, note = 'warn', 'hourglass', 'Score being checked'
    elif state == 'disputed':
        tone, icon, note = 'warn', 'shield-alert', 'Under review'
    elif state == 'completed':
        tone, icon, short = 'done', 'check', terms['done']
    elif state == 'forfeit':
        tone, icon, short = 'done', 'flag', 'W/O'
    elif state == 'cancelled':
        tone, icon, short, note = 'idle', 'ban', '—', 'Cancelled'
    elif mine:
        tone = 'accent'
    lobby = kind == 'br'  # a lobby has a finishing order, not two sides
    show_scores = not lobby and state in SCORE_STATES and m.get('score1') is not None
    winner = 1 if m.get('team1_is_winner') else 2 if m.get('team2_is_winner') else 0
    if mine and state in OPEN_STATES | LIVE_STATES:
        section = 'you'
    elif state in LIVE_STATES:
        section = 'live'
    elif state in WAIT_STATES:
        section = 'wait'
    elif state in DONE_STATES:
        section = 'done'
    elif state == 'cancelled':
        section = 'other'
    else:
        section = 'next'
    match_id = m.get('id')
    return {
        'tone': tone, 'icon': icon, 'short': short, 'note': note, 'section': section, 'mine': mine, 'me1': me1, 'me2': me2,
        'stage': _stage_short(m, fmt, kind), 'bo': f"BO{m['best_of']}" if (m.get('best_of') or 1) > 1 else '',
        'group': str(m.get('group_name') or '').strip(), 'day': m.get('schedule_day_key') or 'tba',
        'ts': int(at.timestamp()) if at else 0, 'time': time_txt, 'at': at,
        'scores': (m.get('score1'), m.get('score2')) if show_scores else None, 'winner': winner,
        'pens': shootout_score(m.get('lobby_info')) if show_scores else None,
        'map': (m.get('lobby_info') or {}).get('map_name') or '',
        'href': reverse('tournaments:match_detail', args=[slug, match_id]) if match_id else '',
        'room': reverse('tournaments:match_room', kwargs={'slug': slug, 'match_id': match_id})
        if (match_id and mine and state in OPEN_STATES | LIVE_STATES) else '',
        'tbd1': not lobby and not m.get('team1_id') and (m.get('planned') or str(m.get('team1_name') or 'TBD').upper() == 'TBD'),
        'tbd2': not lobby and not m.get('team2_id') and (m.get('planned') or str(m.get('team2_name') or 'TBD').upper() == 'TBD'),
    }


def _planned_match(it):
    """A knockout slot with a TOC-planned kick-off but no match yet (it is created once both feeders finish)."""
    def side(p):
        p = p or {}
        return p.get('id'), p.get('name') or p.get('tbd') or 'TBD', p.get('img') or ''
    (id1, n1, l1), (id2, n2, l2) = side(it.get('a')), side(it.get('b'))
    at = _local(it.get('at'))
    return {'id': None, 'planned': True, 'state': 'scheduled', 'starts_at': at, 'round_label': it.get('code') or '',
            'best_of': int(str(it.get('bo') or 'BO1')[2:] or 1), 'group_name': '',
            'team1_id': id1, 'team1_name': n1, 'team1_logo_url': l1, 'team2_id': id2, 'team2_name': n2, 'team2_logo_url': l2,
            'schedule_day_key': at.date().isoformat() if at else 'tba'}


SECTION_META = [('you', 'Your match', 'accent'), ('live', 'Live now', 'live'), ('next', 'Up next', 'ok'),
                ('wait', 'Waiting on scores', 'warn'), ('done', 'Results', 'done'), ('other', 'Other', 'idle')]
SMART_ORDER = {'you': 0, 'live': 1, 'wait': 2, 'next': 3, 'done': 4, 'other': 5}


def _sections(day_matches):
    out = []
    for key, title, tone in SECTION_META:
        items = [m for m in day_matches if m['dx']['section'] == key]
        if key == 'done':
            items = list(reversed(items))
        if items:
            out.append({'key': key, 'title': title, 'tone': tone, 'items': items})
    return out


def _days(matches, today):
    by_day = defaultdict(list)
    for m in matches:
        by_day[m['dx']['day']].append(m)
    days = []
    for key in sorted(k for k in by_day if k != 'tba') + (['tba'] if 'tba' in by_day else []):
        ms = by_day[key]
        try:
            d = datetime.strptime(key, '%Y-%m-%d').date()
        except ValueError:
            d = None
        days.append({
            'key': key, 'is_today': d == today, 'label': 'Today' if d == today else (d.strftime('%a') if d else 'TBA'),
            'num': d.day if d else '–', 'month': d.strftime('%b') if d else '',
            'live': any(m['dx']['section'] == 'live' for m in ms), 'mine': any(m['dx']['mine'] for m in ms),
            'count': len(ms), 'sections': _sections(ms),
        })
    keys = [d['key'] for d in days]
    today_key = today.isoformat()
    default = today_key if today_key in keys else next((k for k in keys if k != 'tba' and k > today_key), keys[-1] if keys else '')
    return days, default


def _form_map(matches, prefix):
    form = defaultdict(list)
    for m in sorted((m for m in matches if str(m.get('state')) == 'completed'), key=lambda x: x['dx']['ts']):
        for side, other in (('1', '2'), ('2', '1')):
            pid = m.get(f'team{side}_id')
            if not pid:
                continue
            if m.get(f'team{side}_is_winner'):
                form[pid].append('w')
            elif m.get(f'team{other}_is_winner'):
                form[pid].append('l')
            else:
                form[pid].append('d')
    return {pid: rs[-3:] for pid, rs in form.items()}


def _groups(rows, form, viewer_ids):
    groups, order = defaultdict(list), []
    for r in rows:
        name = r.get('group_name') or ''
        if name not in order:
            order.append(name)
        r['form'] = form.get(r.get('pid'), [])
        r['zone'] = 'qf' if r.get('is_advancing') else ''
        r['is_me'] = bool(viewer_ids) and r.get('pid') in viewer_ids
        gd = r.get('goal_difference')
        diff = gd if gd is not None else (r.get('map_differential') or r.get('round_difference') or r.get('kill_difference') or 0)
        r['diff'] = diff or 0
        groups[name].append(r)
    out = []
    for n in order:
        advance = sum(1 for r in groups[n] if r['zone'])
        out.append({'name': n or 'Table', 'rows': groups[n], 'mine': any(r['is_me'] for r in groups[n]),
                    'advance': advance, 'note': f'Top {advance} go through' if advance else ''})
    out.sort(key=lambda g: (g["name"].lower(), g["name"]))
    return out


def _segment_state(ms, live_phase, completed_phase):
    if completed_phase:
        return 'done'
    if ms and all(str(m.get('state')) in DONE_STATES | {'cancelled'} for m in ms):
        return 'done'
    return 'now' if (live_phase and ms) else 'next'


def _dates(ms):
    ds = sorted({m['dx']['at'].date() for m in ms if m['dx']['at']})
    if not ds:
        return ''
    a, b = ds[0], ds[-1]
    if a == b:
        return f'{a.day} {a:%b}'
    return f'{a.day}–{b.day} {b:%b}' if a.month == b.month else f'{a.day} {a:%b} – {b.day} {b:%b}'


def _bo(ms):
    c = Counter(m.get('best_of') or 1 for m in ms)
    return c.most_common(1)[0][0] if c else 0


def _road(tournament, matches, context, bracket=None):
    fmt = tournament.format
    live, done = bool(context.get('is_live_phase')), bool(context.get('is_completed_phase'))
    segs = []
    if fmt in ('round_robin', 'swiss') or tournament_kind(tournament) == 'br':
        if tournament_kind(tournament) == 'br':
            by_day = defaultdict(list)
            for m in matches:
                by_day[m['dx']['day']].append(m)
            for i, key in enumerate(sorted(k for k in by_day if k != 'tba'), 1):
                segs.append((f'Day {i}', by_day[key]))
        else:
            segs.append(('League' if fmt == 'round_robin' else 'Swiss rounds', matches))
    else:
        if fmt == 'group_playoff':
            segs.append(('Groups', [m for m in matches if m.get('group_name')]))
        knock = [m for m in matches if not m.get('group_name')]
        if fmt == 'double_elimination':
            from apps.tournaments.services.round_naming import double_elim_lane
            structure = getattr(getattr(tournament, 'bracket', None), 'bracket_structure', None)
            lanes = [('Upper bracket', 'winners'), ('Lower bracket', 'losers'), ('Grand final', 'grand_final')]
            for label, lane in lanes:
                segs.append((label, [m for m in knock if double_elim_lane(m.get('bracket_type'), m.get('round_number'), structure) == lane]))
        elif fmt in ('single_elimination', 'group_playoff') and bracket and bracket[0]['key'] == 'main':
            # the tree knows rounds that have no matches yet (group winners waiting on byes)
            segs.extend((r['title'], [i for i in r['items'] if not i.get('tbd')]) for r in bracket[0]['rounds'])
        else:
            rounds = defaultdict(list)
            for m in knock:
                rounds[m.get('round_number') or 1].append(m)
            labels = [(ROUND_FULL.get(_round_short(rounds[r][0].get('round_label')), rounds[r][0].get('round_label') or f'Round {r}'), rounds[r]) for r in sorted(rounds)]
            if not labels and fmt == 'group_playoff':
                labels = [(rnd.get('round_label'), []) for rnd in (context.get('detail_pre_bracket') or {}).get('rounds', [])]
            if not labels and fmt == 'single_elimination' and (context.get('slots_total') or 0) >= 2:
                size = 1 << ((context['slots_total'] - 1).bit_length())
                while size >= 2:
                    labels.append(({8: 'Quarter-finals', 4: 'Semi-finals', 2: 'Final'}.get(size, f'Round of {size}'), []))
                    size //= 2
            segs.extend(labels)
            if labels and fmt in ('single_elimination', 'group_playoff') and labels[-1][0] != 'Final':
                n = len(labels[-1][1]) // 2 if labels[-1][1] else 0
                while n >= 1:
                    segs.append(({1: 'Final', 2: 'Semi-finals', 4: 'Quarter-finals'}.get(n, f'Round of {n * 2}'), []))
                    n //= 2
    road, seen_now = [], False
    for label, ms in segs:
        st = _segment_state(ms, live, done)
        if st == 'now':
            st = 'next' if seen_now else 'now'
            seen_now = True
        road.append({'label': label, 'short': ROAD_SHORT.get(label, label), 'dates': _dates(ms), 'bo': _bo(ms), 'state': st})
    if live and not seen_now:
        nxt = next((s for s in road if s['state'] == 'next'), None)
        if nxt:
            nxt['state'] = 'now'
    return road


def _mark_halves(rounds):
    """Flag the rounds whose matches feed half as many matches in the next round (they get connector lines)."""
    for i, r in enumerate(rounds):
        r['halves'] = i + 1 < len(rounds) and len(rounds[i + 1]['items']) * 2 == len(r['items'])


ROUND_BY_SIZE = {1: 'Final', 2: 'Semi-finals', 4: 'Quarter-finals'}


def _tree_rounds(tournament, rounds, double_elim=False):
    """Columns laid out from the bracket tree: every slot shows, including rounds whose matches wait
    on byes or earlier results. Double elimination adds the lower bracket, each column in its lane
    (TA-14). None when there is no usable tree."""
    from apps.tournaments.models.bracket import Bracket, BracketNode
    from apps.tournaments.services.participant_identity import ParticipantIdentityService
    from apps.tournaments.services.round_naming import double_elim_lane, double_elim_node_label

    bracket = Bracket.objects.filter(tournament=tournament).first()
    if bracket is None:
        return None
    types = [BracketNode.MAIN, BracketNode.LOSERS] if double_elim else [BracketNode.MAIN]
    nodes = list(BracketNode.objects.filter(bracket=bracket, bracket_type__in=types, is_bye=False)
                 .order_by('round_number', 'match_number_in_round'))
    by_id = {m.get('id'): m for r in rounds for m in r['items']}
    if not nodes or not all(n.match_id is None or n.match_id in by_id for n in nodes):
        return None
    try:
        idents = ParticipantIdentityService.for_match_participants(
            tournament, {p for n in nodes for p in (n.participant1_id, n.participant2_id) if p})
    except Exception:
        idents = {}

    def slot(pid, name):
        ident = idents.get(pid) or {}
        return {'name': ident.get('name') or name or '', 'image': ident.get('logo_url') or ident.get('avatar_url') or ''}

    if double_elim:
        structure = bracket.bracket_structure
        lane_order = {'winners': 0, 'losers': 1, 'grand_final': 2}
        cols = {}
        for n in nodes:
            item = by_id.pop(n.match_id) if n.match_id else {
                'tbd': True, 'slots': [slot(n.participant1_id, n.participant1_name), slot(n.participant2_id, n.participant2_name)]}
            lane = double_elim_lane(n.bracket_type, n.round_number, structure)
            key = (lane_order[lane], n.bracket_type, n.round_number)
            cols.setdefault(key, {'title': double_elim_node_label(n.bracket_type, n.round_number, structure),
                                  'lane': lane, 'items': []})['items'].append(item)
        return [cols[k] for k in sorted(cols)]

    titles = {r['rn']: r['title'] for r in rounds}
    cols = {}
    for n in nodes:
        item = by_id.pop(n.match_id) if n.match_id else {
            'tbd': True, 'slots': [slot(n.participant1_id, n.participant1_name), slot(n.participant2_id, n.participant2_name)]}
        cols.setdefault(n.round_number, []).append(item)
    for r in rounds:  # matches outside the main tree (e.g. third place) stay in their round
        cols.setdefault(r['rn'] or 0, []).extend(m for m in r['items'] if m.get('id') in by_id)
    return [{'title': titles.get(rn) or ROUND_BY_SIZE.get(len(items), f'Round of {len(items) * 2}'),
             'lane': 'main', 'items': items} for rn, items in sorted(cols.items())]


def _bracket(context, matches, fmt, tournament=None):
    """Round columns for the tree. Single elimination gets TBD rounds up to the final."""
    rounds = []
    for rnd in context.get('bracket_rounds') or []:
        items = [m for m in rnd.get('matches') or [] if not m.get('group_name')]
        if items:
            rounds.append({'title': ROUND_FULL.get(_round_short(rnd.get('round_label')), rnd.get('round_label')),
                           'lane': rnd.get('lane') or 'main', 'items': items, 'rn': rnd.get('round_number')})
    if fmt == 'double_elimination':
        tree = _tree_rounds(tournament, rounds, double_elim=True) if tournament is not None and rounds else None
        if tree:
            rounds = tree
        lanes = [('winners', 'Upper bracket', 'chevrons-up', 'ok'), ('losers', 'Lower bracket', 'repeat', 'warn'),
                 ('grand_final', 'Grand final', 'crown', 'gold')]
        secs = [{'key': k, 'title': t, 'icon': i, 'tone': tone, 'rounds': [r for r in rounds if r['lane'] == k]}
                for k, t, i, tone in lanes]
        main = [r for r in rounds if r['lane'] == 'main']
        if main:
            secs[0]['rounds'] = main + secs[0]['rounds']
        for s in secs:
            _mark_halves(s['rounds'])
        return [s for s in secs if s['rounds']]
    if not rounds:
        return []
    tree = _tree_rounds(tournament, rounds) if tournament is not None else None
    if tree:
        rounds = tree
    else:
        n = len(rounds[-1]['items']) // 2
        while n >= 1:
            rounds.append({'title': ROUND_BY_SIZE.get(n, f'Round of {n * 2}'),
                           'lane': 'main', 'items': [{'tbd': True} for _ in range(n)]})
            n //= 2
    _mark_halves(rounds)
    return [{'key': 'main', 'title': '', 'rounds': rounds}]


def _seed_slot(text):
    """'A1 · Name' -> seed A1 + name; 'Seed #3' -> seed #3; 'Winner QF1' -> a path from the previous round."""
    text = str(text or 'TBD').strip()
    if ' · ' in text:
        seed, name = text.split(' · ', 1)
        return {'seed': seed.strip(), 'name': name.strip(), 'ghost': False}
    if text.lower().startswith('seed #'):
        num = text[6:].split(' ', 1)[0]
        return {'seed': f'#{num}', 'name': 'Qualifier', 'ghost': True}
    if text.lower().startswith('winner'):
        return {'seed': '', 'name': text, 'ghost': True}
    if len(text) <= 3 and text[:1].isalpha() and text[1:].isdigit():
        return {'seed': text, 'name': f'Group {text[0]} #{text[1:]}', 'ghost': True}
    return {'seed': '', 'name': text, 'ghost': text.upper() == 'TBD'}


def _pre_bracket(pre):
    """The projected knockout tree for Group + Playoff before knockout matches exist."""
    if not pre or not pre.get('rounds'):
        return None
    rounds = []
    for rnd in pre['rounds']:
        label = rnd.get('round_label') or ''
        short = _round_short(label)
        short = {'Grand Final': 'Final'}.get(short, short)
        title = ROUND_FULL.get(short, 'Final' if short == 'Final' else label)
        ms = rnd.get('matches') or []
        prev = rounds[-1] if rounds else None
        items = []
        for j, pm in enumerate(ms):
            slots = []
            for k, key in enumerate(('team1', 'team2')):
                t = pm.get(key)
                if prev and str(t).startswith('Winner Prev'):
                    t = f"Winner {prev['code']} {2 * j + k + 1}"
                slots.append(_seed_slot(t))
            items.append({'code': f'{short} {j + 1}' if len(ms) > 1 else short, 'slots': slots})
        rounds.append({'title': title, 'code': short, 'items': items})
    _mark_halves(rounds)
    return {'rounds': rounds, 'live': bool(pre.get('provisional_from_standings'))}


def _semifinal_losers(context):
    """The two knockout semi-finalists who went out (third place when no bronze match was played)."""
    out = []
    for rnd in context.get('bracket_rounds') or []:
        if _round_short(rnd.get('round_label')) != 'SF':
            continue
        for m in rnd.get('matches') or []:
            for side, other in (('1', '2'), ('2', '1')):
                if m.get(f'team{side}_is_winner') and m.get(f'team{other}_name'):
                    out.append({'name': m[f'team{other}_name'], 'image': m.get(f'team{other}_logo_url') or ''})
    return out


def _podium(tournament, completed, losers=(), fingerprint=''):
    from apps.common.public_cache import public_cache_get_or_set
    from apps.tournaments.services.rewards_read_model import TournamentRewardsReadModel
    from apps.tournaments.templatetags.tournament_filters import reward_amount
    try:
        # ~20 queries; spectator-safe and the same for every viewer. shortcut: payout/certificate changes without a
        # score change show after at most 2 minutes.
        payload = public_cache_get_or_set(f'detail:prizes:v1:{tournament.id}:{fingerprint}',
                                          lambda: TournamentRewardsReadModel.public_payload(tournament), 120)
    except Exception:
        return [], [], []
    rows = []
    for p in payload.get('placements') or []:
        parts = []
        if p.get('fiat'):
            parts.append(reward_amount(p['fiat'], payload.get('currency') or 'BDT'))
        if p.get('coins'):
            parts.append(f"{p['coins']:,} coins")
        winner = (p.get('winner') or {}) if completed else {}
        rows.append({'rank': p.get('rank'), 'label': p.get('rank_label'), 'title': p.get('title'),
                     'amount': ' + '.join(parts) or (f"{p.get('percent')}%" if p.get('percent') else ''),
                     'pct': p.get('percent') or 0, 'winner': winner.get('name') or '', 'image': winner.get('avatar_url') or winner.get('logo_url') or ''})
    top = {r['rank']: r for r in rows if r['rank'] in (1, 2, 3)}
    if completed and 3 in top and not top[3]['winner'] and losers:
        top[3]['group'] = list(losers)[:2]
    podium = [top[k] for k in (2, 1, 3) if k in top]
    awards = []
    for a in payload.get('special_awards') or []:
        parts = []
        if a.get('fiat'):
            parts.append(reward_amount(a['fiat'], payload.get('currency') or 'BDT'))
        if a.get('coins'):
            parts.append(f"{a['coins']:,} coins")
        who = '' if (a.get('awaiting_recipient') or a.get('pre_completion_pending')) else (a.get('recipient_name') or '')
        icon = str(a.get('icon') or '')
        awards.append({'title': a.get('title') or 'Special award', 'icon': icon if re.fullmatch(r'[a-z0-9-]{2,30}', icon) else 'medal',
                       'text': a.get('description') or '', 'amount': ' + '.join(parts) or a.get('reward_text') or '',
                       'who': who, 'image': (a.get('avatar_url') or a.get('image_url') or '') if who else ''})
    return podium, [r for r in rows if r['rank'] not in (1, 2, 3)], awards


def _rule_keys(tournament, matches, kind):
    from apps.tournaments.services.match_lobby_service import LOBBY_CLOSES_AFTER_MINUTES, LOBBY_OPENS_BEFORE_MINUTES
    check_in = getattr(tournament, 'check_in_minutes_before', None) if getattr(tournament, 'enable_check_in', False) else None
    keys = [('door-open', 'ok', f'{LOBBY_OPENS_BEFORE_MINUTES} min before', 'Your match room opens', True),
            ('timer', 'warn', f'{LOBBY_CLOSES_AFTER_MINUTES} min after', 'Late limit, then a no-show review', True)]
    if kind == 'br':  # squads join one shared lobby with the room ID the organizer sends to the Hub
        keys = [('door-open', 'ok', 'In your Hub', 'Room ID and password for every lobby', True)]
    if check_in:
        keys.append(('hand', 'info', f'{check_in} min before', 'Check in to hold your spot', True))
    else:
        keys.append(('upload', 'info', 'Screenshot', 'The winner uploads the final score', False))
    if kind == 'br':
        keys.append(('crosshair', 'accent', 'Place + kills', 'Points for finishing high, plus every kill', False))
    else:
        bos = sorted({m.get('best_of') or 1 for m in matches}) or [1]
        if len(bos) > 1:
            keys.append(('swords', 'accent', f'Best of {bos[0]} → {bos[-1]}', 'Series get longer in later rounds', False))
        else:
            keys.append(('swords', 'accent', f'Best of {bos[0]}', 'One game decides the match' if bos[0] == 1 else f'First to {bos[0] // 2 + 1} wins takes it', False))
    start = KIND_TERMS[kind]['start']
    steps = [(-LOBBY_OPENS_BEFORE_MINUTES, 'door-open', 'ok', 'Room opens', 'Your private match room'),
             (0, 'play', 'accent', start, 'Play your match'),
             (LOBBY_CLOSES_AFTER_MINUTES, 'timer', 'warn', 'Late limit', 'After this, a no-show review')]
    if kind == 'br':
        steps = [(-1, 'door-open', 'ok', 'Room ID', 'The organizer sends it to your Hub'), (0, 'play', 'accent', start, 'Every squad plays the same lobby')]
    if check_in:
        steps.append((-check_in, 'hand', 'info', 'Check in', 'Tap to confirm you are here'))
    steps.sort(key=lambda s: s[0])
    return ([{'icon': i, 'tone': t, 'value': v, 'label': lab, 'when': w} for i, t, v, lab, w in keys],
            [{'icon': i, 'tone': t, 'title': ti, 'text': tx,
              'at': 'Start time' if off == 0 else 'Before the start' if off == -1 else f'{abs(off)} min {"before" if off < 0 else "after"}'} for off, i, t, ti, tx in steps])


def _step(context, matches, groups, viewer_ids, terms, slug, page_phase, kind):
    """The viewer's one next move: organizer tools, or the participant's match-day step."""
    if context.get('viewer_can_manage') and not context.get('view_as_spectator'):
        return {'tone': 'accent', 'icon': 'settings-2', 'kicker': 'You run this event', 'title': 'Organizer tools',
                'text': 'Scores, schedule, check-ins and announcements live in the Tournament Operations Center.',
                'url': f'/toc/{slug}/', 'label': 'Manage in TOC', 'organizer': True}
    if not viewer_ids:
        return None
    hub = reverse('tournaments:tournament_hub', kwargs={'slug': slug})
    if kind == 'br':  # every squad plays every lobby
        lobby = min((m for m in matches if m['dx']['section'] in ('live', 'next')),
                    key=lambda m: (m['dx']['section'] != 'live', not m['dx']['ts'], m['dx']['ts']), default=None)
        if lobby:
            d, at = lobby['dx'], lobby['dx']['at']
            live = d['section'] == 'live'
            return {'tone': 'live' if live else 'accent', 'icon': 'swords' if live else 'calendar-clock',
                    'kicker': 'Your lobby is live' if live else 'Your next lobby',
                    'title': d['stage'] if live else f"{at:%a} {at.day} {at:%b} · {d['time']}" if at else 'Time to be set',
                    'text': f"{' · '.join(x for x in (d['stage'], d['map']) if x)}. The room ID and password are in your Hub.",
                    'url': f'{hub}#matches', 'label': 'Open my Hub'}
    mine = [m for m in matches if m['dx']['mine']]

    def vs(m):
        return m.get('team2_name') if m['dx']['me1'] else m.get('team1_name')

    def pick(section):
        return next((m for m in mine if m['dx']['section'] == section), None)

    m = pick('you')
    if m and str(m.get('state')) == 'live':
        return {'tone': 'live', 'icon': 'swords', 'kicker': 'Your match', 'title': 'You are playing',
                'text': f"vs {vs(m) or 'TBD'} · {m['dx']['stage']}. Send the score from the match room when you finish.",
                'url': m['dx']['room'], 'label': 'Open match room'}
    if m:
        return {'tone': 'ok', 'icon': 'door-open', 'kicker': 'Your next step', 'title': 'Your room is open',
                'text': f"vs {vs(m) or 'TBD'} · {' · '.join(x for x in (m['dx']['stage'], m['dx']['bo']) if x)}. Check in, get the room code, play, then send the score.",
                'url': m['dx']['room'], 'label': 'Open match room'}
    m = pick('wait')
    if m:
        sc = m['dx']['scores'] or ('', '')
        return {'tone': 'warn', 'icon': 'hourglass', 'kicker': 'Your last match', 'title': 'Score being checked',
                'text': f"vs {vs(m) or 'TBD'} · {sc[0]}–{sc[1]}. The organizer confirms it soon.",
                'url': m['dx']['href'], 'label': 'Open Match Center'}
    m = pick('next')
    if m:
        at = m['dx']['at']
        when = f"{at:%a} {at.day} {at:%b} · {m['dx']['time']}" if at else 'Time to be set'
        return {'tone': 'accent', 'icon': 'calendar-clock', 'kicker': f"Your next {terms['start'].lower()}", 'title': when,
                'text': f"vs {vs(m) or 'TBD'} · {' · '.join(x for x in (m['dx']['stage'], m['dx']['bo']) if x)}. The room opens 30 min before.",
                'url': hub, 'label': 'Open my Hub'}
    if page_phase in ('registration', 'upcoming'):
        return {'tone': 'ok', 'icon': 'check', 'kicker': 'Registered', 'title': 'You are in',
                'text': 'Your matches appear here and in your Hub once the draw is out.', 'url': hub, 'label': 'Open my Hub'}
    row = next((r for g in groups for r in g['rows'] if r.get('is_me')), None)
    if row and row.get('zone') and page_phase == 'live':
        return {'tone': 'ok', 'icon': 'party-popper', 'kicker': 'Group stage', 'title': 'You are through',
                'text': 'You finished in a qualifying spot. Your next match appears here once it is drawn.',
                'url': hub, 'label': 'Open my Hub'}
    return {'tone': 'idle', 'icon': 'flag', 'kicker': 'Your matches', 'title': 'All played',
            'text': 'Thanks for playing. Follow the rest of the event here.', 'url': hub, 'label': 'Open my Hub'}


def _pair(cards, narrow_first=False):
    """Bento rows: each wide card (7/12) sits beside the next narrow one (5/12); anything left spans the row."""
    wides = [k for k, t in cards if t == 'w']
    narrows = [k for k, t in cards if t == 'n']
    out = []
    while wides or narrows:
        if wides and narrows:
            w, n = wides.pop(0), narrows.pop(0)
            out += [(n, 5), (w, 7)] if narrow_first else [(w, 7), (n, 5)]
        else:
            out.append(((wides or narrows).pop(0), 12))
    return out


def _widgets(widgets):
    """Organizer widgets that have content. Empty or switched-off widgets never render."""
    w = widgets or {}

    def on(key):
        return bool((w.get(key) or {}).get('enabled'))

    cards = []
    poll = w.get('poll') or {}
    placeholder = {'option a', 'option b'}
    real_questions = [q for q in poll.get('questions') or []
                      if q.get('options') and {str(o.get('name', '')).strip().lower() for o in q['options']} - placeholder]
    if on('poll') and poll.get('active', True) and real_questions:
        cards.append(('poll', 'w'))
    if on('bottom_board') and ((w['bottom_board'].get('banner_url')) or w['bottom_board'].get('logos')):
        cards.append(('partners', 'w'))
    if on('sponsor') and (w['sponsor'].get('title') or w['sponsor'].get('logo_url')):
        cards.append(('sponsor', 'n'))
    if on('talent') and w['talent'].get('items'):
        cards.append(('talent', 'n'))
    if on('bounty') and (w['bounty'].get('title') or w['bounty'].get('task')):
        cards.append(('bounty', 'n'))
    return cards


def _layout(page_phase, *, step, feature, feed, snap, champ, media, stream, prizes, widgets, venue, about,
            stars=False, private=False):
    rows = []
    if private:
        rows.append(('private', 12))
    if page_phase == 'cancelled':
        rows.append(('cancel', 12))
    elif page_phase in ('registration', 'upcoming'):
        first = 'reg' if page_phase == 'registration' else 'start'
        rows += _pair([(first, 'n'), ('step' if step else 'how', 'w')], narrow_first=True)
    elif page_phase == 'completed':
        rows += _pair(([('champ', 'w')] if champ else []) + ([('snap', 'n')] if snap else [])
                      + ([('feed', 'w')] if feed else []))
    else:
        top = 'stream' if stream else ('feature' if feature else None)
        cards = [(top, 'w')] if top else []
        if step:
            cards.append(('step', 'n'))
        elif top == 'stream' and feature:
            cards.append(('feature', 'n'))
        if feed:
            cards.append(('feed', 'w'))
        if snap:
            cards.append(('snap', 'n'))
        if prizes and sum(t == 'n' for _, t in cards) < sum(t == 'w' for _, t in cards):
            cards.append(('prize', 'n'))  # visitors have no next-step card: the prizes fill that slot
            prizes = False
        rows += _pair(cards)
    if stars and page_phase in ('live', 'completed'):
        rows.append(('stars', 12))
    if media:
        rows.append(('media', 12))
    if stream and page_phase != 'live':
        rows.append(('stream', 12))
    rows += _pair([('rules', 'w')] + ([('prize', 'n')] if prizes else []))
    rows += _pair(widgets)
    if venue:
        rows.append(('venue', 12))
    rows += _pair(([('about', 'w')] if about else []) + [('org', 'n')])
    return rows


def _start_offset(tournament, now):
    """Ring for the countdown: fills up over the last seven days before the start."""
    start = getattr(tournament, 'tournament_start', None)
    if not start:
        return 100
    days = max((start - now).total_seconds(), 0) / 86400
    return round(min(days, 7) * 100 / 7)


def _smart(items, n):
    return sorted(items, key=lambda m: (SMART_ORDER[m['dx']['section']], m['dx']['ts']))[:n]


def build(tournament, context, user):
    """Return the ``dx`` presentation dict for detail.html. Mutates match/standing/participant rows in place."""
    from apps.tournaments.templatetags.tournament_filters import configured_placement_rewards

    kind = tournament_kind(tournament)
    is_team, prefix = _identity_keys(tournament)
    terms = dict(KIND_TERMS[kind])
    terms['unit'] = ('Squad' if kind == 'br' else 'Team') if is_team else 'Player'
    terms['units'] = terms['unit'] + 's'
    _apply_identities(tournament, context)

    from apps.tournaments.services import competition_display
    # What the organizer shares publicly (TOC > Event page). Players and staff always see everything (TCR-19).
    insider = not context.get('view_as_spectator') and competition_display.viewer_is_insider(tournament, user)
    show = {k: insider or competition_display.is_public(tournament, k) for k in competition_display.PUBLIC_KEYS}
    is_private = competition_display.public_display(tournament)['private']

    now = timezone.localtime()
    today = now.date()
    viewer_ids = set(int(x) for x in (context.get('viewer_participant_ids') or []))
    if context.get('view_as_spectator'):
        viewer_ids = set()
    matches = list(context.get('matches') or [])
    prize_total = configured_placement_rewards(tournament)
    tree_vm = None
    if tournament.format in ('single_elimination', 'group_playoff'):
        from apps.tournaments.services import bracket_view_model
        try:
            tree_vm = bracket_view_model.build(tournament, viewer_ids=viewer_ids, prize=prize_total)
        except Exception:  # the older round columns still render
            logger.exception('Bracket view model failed for tournament %s', tournament.id)
    tree_items = [i for r in (tree_vm or {}).get('rounds', []) for i in r['items'] if i.get('kind') == 'match']
    if tree_vm and tree_vm.get('third'):
        tree_items.append(tree_vm['third'])
    codes = {i['mid']: i['code'] for i in tree_items if i.get('mid') and i.get('code')}
    matches += [_planned_match(i) for i in tree_items if not i.get('mid') and i.get('at')]
    for m in matches:
        m['dx'] = _match_view(m, slug=tournament.slug, fmt=tournament.format, kind=kind, terms=terms,
                              viewer_ids=viewer_ids, now=now, today=today,
                              time_fmt=context.get('detail_time_format') or '12h')
        if m.get('id') in codes:  # the bracket's own code (P3, QF1, SF2, Final) is short and matches the tree
            m['dx']['stage'] = _round_short(codes[m['id']])
    matches.sort(key=lambda m: (m['dx']['ts'] or 10 ** 12, m.get('match_number') or 0))
    # Changes whenever any match state or score changes: keys the short-lived caches below.
    fingerprint = hashlib.md5(repr([(m.get('id'), m.get('state'), m.get('participant1_score'), m.get('participant2_score'))
                                    for m in matches]).encode()).hexdigest()[:16]
    days, default_day = _days(matches, today)
    form = _form_map(matches, prefix)
    groups = _groups(list(context.get('standings_primary') or []), form, viewer_ids)
    fmt = tournament.format

    todays = [m for m in matches if m['dx']['day'] == today.isoformat()]
    if todays:
        feed_title, feed = 'Today', _smart(todays, 5)
    else:
        upcoming = [m for m in matches if m['dx']['section'] in ('you', 'live', 'next', 'wait')]
        feed_title, feed = ('Up next', _smart(upcoming, 5)) if upcoming else (
            'Latest results', list(reversed([m for m in matches if m['dx']['section'] == 'done']))[:5])
    live = [m for m in matches if m['dx']['section'] in ('live', 'you') and str(m.get('state')) == 'live']
    feature = next((m for m in live if not m['dx']['mine']), live[0] if live else None)
    feature_title = 'Live now' if feature else ''
    if not feature:
        nxt = [m for m in matches if m['dx']['section'] in ('next', 'you') and not (m['dx']['tbd1'] and m['dx']['tbd2'])]
        if nxt:
            feature, feature_title = nxt[0], 'Up next'
        else:
            done = [m for m in matches if m['dx']['section'] == 'done']
            if done:
                feature, feature_title = done[-1], 'Latest result'

    if feature and len(feed) == 1 and feed[0] is feature:
        feed = []  # one match: the feature card already shows it
    completed = bool(context.get('is_completed_phase'))
    podium, prize_rows, awards = _podium(tournament, completed, _semifinal_losers(context), fingerprint=fingerprint)
    bracket = _bracket(context, matches, fmt, tournament) if fmt in ('single_elimination', 'double_elimination', 'group_playoff') and show['bracket'] else []
    if not show['results']:
        feature, feature_title, feed, live = None, '', [], []
        podium, champion_hidden = [], True
    else:
        champion_hidden = False
    road = _road(tournament, matches, context, bracket)
    now_seg = next((s['label'] for s in road if s['state'] == 'now'), '')
    champion = next((p for p in podium if p['rank'] == 1 and p['winner']), None)
    if not champion and completed and context.get('podium') and not champion_hidden:
        first = context['podium'][0]
        name = getattr(getattr(first, 'team', None), 'name', '') or getattr(getattr(first, 'player', None), 'username', '')
        champion = {'winner': name, 'image': ''} if name else None

    phase = context.get('tournament_phase') or tournament.status
    if context.get('is_cancelled'):
        page_phase = 'cancelled'
    elif completed:
        page_phase = 'completed'
    elif context.get('is_live_phase'):
        page_phase = 'live'
    elif phase == 'registration_open':
        page_phase = 'registration'
    else:
        page_phase = 'upcoming'

    has_table = bool(groups) and (fmt in ('group_playoff', 'round_robin', 'swiss') or kind == 'br') and show['standings']
    snap_group = groups[0] if (groups and has_table) else None
    snap_round = None
    if not has_table and bracket:
        sec = bracket[0]
        snap_round = next((r for r in sec['rounds'] if any(not i.get('tbd') and i['dx']['section'] != 'done' for i in r['items'])), sec['rounds'][-1])
        snap_round = {'title': (sec['title'] + ' · ' if sec['title'] else '') + snap_round['title'],
                      'items': [i for i in snap_round['items'] if not i.get('tbd')]} if snap_round else None

    stars, stats, stats_share = {}, None, None
    if show['stats'] and page_phase in ('live', 'completed'):
        from django.urls import reverse
        from apps.common.seo import site_url
        from apps.tournaments.services import tournament_stats
        def _stats_bundle():
            boot = tournament_stats.golden_boot(tournament)
            potm = tournament_stats.latest_player_of_the_match(tournament) if show['results'] else None
            model = tournament_stats.build(tournament, viewer_ids=viewer_ids)
            if model and not (model['totals']['matches'] and (model['featured'] or model['boards'])):
                model = None
            share = tournament_stats.share_payload(
                tournament, model, url=site_url().rstrip('/') + reverse('tournaments:detail', args=[tournament.slug]))
            return {'boot': boot, 'potm': potm}, model, share

        try:
            # Two full stats builds plus name lookups per page view; any score change gives a new key (shortcut:
            # stat-sheet or POTM edits without a score change show after at most 2 minutes).
            key = f"detail:stats:v1:{tournament.id}:{fingerprint}:{int(show['results'])}:{','.join(map(str, sorted(viewer_ids)))}"
            from apps.common.public_cache import public_cache_get_or_set
            stars, stats, stats_share = public_cache_get_or_set(key, _stats_bundle, 120)
        except Exception:
            logger.exception('Detail stats failed for tournament %s', tournament.id)

    tabs = [('overview', 'Overview', '')]
    if matches and show['results']:
        badge = f"{len(todays)} today" if (todays and page_phase == 'live') else ''
        tabs.append(('matches', terms['matches'], badge))
    if has_table:
        tabs.append(('standings', terms['table'], ''))
    if bracket or (fmt == 'group_playoff' and context.get('detail_pre_bracket') and show['bracket']):
        tabs.append(('bracket', 'Bracket', ''))
    if stats:
        tabs.append(('stats', 'Stats', ''))
    if context.get('show_participants', True):
        tabs.append(('players', terms['units'], ''))
    tabs += [('rules', 'Rules', ''), ('prizes', 'Prizes', '')]

    # The hero is wide: only the banner belongs there. A listing thumbnail (often a square logo) is the last resort.
    poster = getattr(tournament, 'banner_image', None) or None
    thumb = getattr(tournament, 'thumbnail_image', None) or None

    bracket_vm = tree_vm if bracket and fmt in ('single_elimination', 'group_playoff') else None
    step = _step(context, matches, groups, viewer_ids, terms, tournament.slug, page_phase, kind)
    stream = context.get('featured_stream') or {}
    layout = _layout(
        page_phase, step=step, feature=feature, feed=feed, snap=snap_group or snap_round, champ=bool(podium or champion),
        media=bool(context.get('announcements')), stream=bool(stream.get('embed_url')),
        prizes=bool(podium or prize_rows or awards) and not (completed and (podium or champion)),
        widgets=_widgets(context.get('detail_widgets')),
        venue=str(getattr(tournament, 'mode', '') or '').lower() in ('lan', 'hybrid') and bool(getattr(tournament, 'venue_name', '')),
        about=bool(context.get('event_description')),
        stars=bool(stars.get('boot') or stars.get('potm')), private=is_private and not insider)
    filled, total = context.get('slots_filled') or 0, context.get('slots_total') or 0
    rule_keys, rule_steps = _rule_keys(tournament, matches, kind)
    return {
        'tiebreak_note': tiebreak_note(tournament), 'kind': kind, 'terms': terms, 'phase': page_phase, 'tabs': tabs, 'tab_keys': [t[0] for t in tabs],
        'poster': poster, 'thumb': thumb, 'step': step, 'layout': layout,
        'game_art': getattr(tournament.game, 'card_image', None) or getattr(tournament.game, 'banner', None) or None,
        'game_logo': getattr(tournament.game, 'logo', None) or getattr(tournament.game, 'icon', None) or None,
        'pre_bracket': _pre_bracket(context.get('detail_pre_bracket')) if not bracket and show['bracket'] else None,
        'stars': stars, 'show': show, 'stats': stats, 'stats_share': stats_share,
        'started': bool(tournament.tournament_start and tournament.tournament_start <= timezone.now()),
        'matches': matches, 'days': days, 'default_day': default_day, 'groups': groups,
        'has_groups': len(groups) > 1, 'any_advance': any(g['advance'] for g in groups), 'has_table': has_table, 'bracket': bracket, 'bracket_vm': bracket_vm,
        'group_keys': sorted({m['dx']['group'] for m in matches if m['dx']['group']}),
        'feed_title': feed_title, 'feed': feed, 'feed_count': len(todays) if todays else len(matches),
        'feature': feature, 'feature_title': feature_title, 'live_count': len(live),
        'snap_group': snap_group, 'snap_round': snap_round, 'road': road, 'now_label': now_seg,
        'champion': champion, 'podium': podium, 'prize_rows': prize_rows, 'awards': awards, 'prize_total': prize_total,
        'rule_keys': rule_keys, 'rule_steps': rule_steps, 'slots_left': max(total - filled, 0),
        'slots_pct': round(filled * 100 / total) if total else 0,
        'slots_off': 100 - (round(filled * 100 / total) if total else 0),
        'start_off': _start_offset(tournament, now),
        'viewer_is_participant': bool(viewer_ids), 'has_media': bool(poster or thumb) or bool(context.get('announcements')),
    }
