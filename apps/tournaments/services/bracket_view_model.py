"""
Knockout bracket view model shared by the tournament Detail Bracket tab and the Hub Bracket.

Built from the BracketNode tree (the authoritative structure), so both pages show the same
rounds, byes, seeds, scores and paths. Rendered client-side by static/tournaments/js/ol-bracket.js.
Single elimination and Group + Playoff only; double elimination keeps its own renderer.
"""
from __future__ import annotations

from django.urls import reverse
from django.utils import timezone

LIVE = {'live'}
DONE = {'completed', 'forfeit'}
REVIEW = {'pending_result', 'disputed'}
BYE_WEIGHT = 0.62  # a bye pill is shorter than a match card; slots are sized by this weight


def _when(dt):
    if not dt:
        return 'Date TBA'
    dt = timezone.localtime(dt)
    hour = dt.hour % 12 or 12
    return f"{dt.day} {dt:%b} · {hour}:{dt:%M} {'AM' if dt.hour < 12 else 'PM'}"


def _iso(dt):
    return dt.isoformat() if dt else None


def _seeds(tournament, pids):
    """participant id -> 'A1' (group letter + finishing place) for Group + Playoff events."""
    if tournament.format != 'group_playoff' or not pids:
        return {}
    from apps.tournaments.models.group import GroupStanding
    is_team = str(getattr(tournament, 'participation_type', '') or '').lower() == 'team'
    rows = GroupStanding.objects.filter(group__tournament=tournament, group__is_deleted=False, is_deleted=False)
    out = {}
    for row in rows.select_related('group'):
        pid = row.team_id if is_team else row.user_id
        letter = str(row.group.name or '').strip()[-1:].upper()
        if pid in pids and letter.isalpha() and row.rank:
            out[pid] = f'{letter}{row.rank}'
    return out


def _round_names(count, struct_rounds):
    names = {}
    for i in range(count):
        rn, from_end = i + 1, count - 1 - i
        named = str((struct_rounds.get(rn) or {}).get('round_name') or '')
        if from_end == 0:
            names[rn] = ('Final', 'F')
        elif from_end == 1:
            names[rn] = ('Semi-finals', 'SF')
        elif from_end == 2:
            names[rn] = ('Quarter-finals', 'QF')
        elif 'playoff' in named.lower():
            names[rn] = ('Playoff Round', 'P')
        else:
            names[rn] = (f'Round of {2 ** (from_end + 1)}', f'R{2 ** (from_end + 1)}-')
    return names


def build(tournament, *, viewer_ids=(), prize=''):
    """Return the view model dict, or None when there is no single-elimination tree to draw."""
    from apps.tournaments.models.bracket import Bracket, BracketNode
    from apps.tournaments.services.participant_identity import ParticipantIdentityService

    if tournament.format not in ('single_elimination', 'group_playoff'):
        return None
    bracket = Bracket.objects.filter(tournament=tournament).first()
    if bracket is None:
        return None
    nodes = list(BracketNode.objects.filter(bracket=bracket).select_related('match'))
    from apps.tournaments.services import knockout_plan
    plan = knockout_plan.planned_times(tournament)  # kick-offs set in the TOC before a match exists
    main = [n for n in nodes if n.bracket_type == BracketNode.MAIN]
    roots = [n for n in main if not n.parent_node_id]
    if not main or len(roots) != 1:
        return None
    final = roots[0]
    third = next((n for n in nodes if n.bracket_type == BracketNode.THIRD_PLACE), None)

    kids = {}
    for n in main:
        if n.parent_node_id:
            kids.setdefault(n.parent_node_id, []).append(n)
    for lst in kids.values():
        lst.sort(key=lambda n: (n.parent_slot or 0, n.match_number_in_round))

    pids = {p for n in nodes for p in (n.participant1_id, n.participant2_id) if p}
    try:
        idents = ParticipantIdentityService.for_match_participants(tournament, pids)
    except Exception:
        idents = {}
    seeds = _seeds(tournament, pids)
    is_team = tournament.participation_type == 'team'
    finished = 'Full time' if getattr(tournament.game, 'category', '') == 'SPORTS' else 'Finished'
    viewer_ids = {int(v) for v in viewer_ids or () if str(v).isdigit()}
    struct = bracket.bracket_structure or {}
    struct_rounds = {int(r.get('round_number') or 0): r for r in struct.get('rounds') or [] if isinstance(r, dict)}
    rounds_total = max(n.round_number for n in main)
    names = _round_names(rounds_total, struct_rounds)
    code_maps = {1: struct.get('playoff_codes') or {}, 2: struct.get('r2_match_codes') or {},
                 3: struct.get('r3_match_codes') or {}, 4: struct.get('r4_match_codes') or {}}

    def player(pid, fallback):
        if not pid:
            return None
        ident = idents.get(pid) or {}
        return {'id': pid, 'name': ident.get('name') or fallback or 'TBD',
                'img': ident.get('logo_url') or ident.get('avatar_url') or '',
                'seed': seeds.get(pid, ''), 'me': pid in viewer_ids}

    # Codes in tree order, so P1..P4 / QF1..QF4 read top to bottom.
    order = {}

    def walk(n):
        for k in kids.get(n.id, []):
            walk(k)
        order.setdefault(n.round_number, []).append(n)
    walk(final)

    codes = {}
    for rn, lst in order.items():
        matches = [n for n in lst if not n.is_bye]
        short = names[rn][1]
        for i, n in enumerate(matches, 1):
            mapped = (code_maps.get(rn) or {}).get(str(n.match_number_in_round))
            codes[n.id] = mapped if mapped and rn < rounds_total else ('Final' if rn == rounds_total else f'{short}{i}')

    def weight(n):
        ks = kids.get(n.id)
        return sum(weight(k) for k in ks) if ks else (BYE_WEIGHT if n.is_bye else 1)

    href = lambda m: reverse('tournaments:match_detail', args=[tournament.slug, m.id]) if m else ''

    def item(n):
        if n.is_bye:
            p = player(n.participant1_id or n.participant2_id, n.participant1_name or n.participant2_name)
            return {'kind': 'bye', 'id': f'n{n.id}', 'w': weight(n), 'p': p,
                    'note': f"Goes straight to {codes.get(n.parent_node_id, 'the next round')}"}
        m = n.match
        slots = []
        for i, (pid, nm) in enumerate(((n.participant1_id, n.participant1_name), (n.participant2_id, n.participant2_name))):
            p = player(pid, nm)
            if not p:
                feeder = next((k for k in kids.get(n.id, []) if (k.parent_slot or 0) == i + 1), None)
                p = {'tbd': f"Winner of {codes[feeder.id]}" if feeder is not None and feeder.id in codes else 'To be decided'}
            slots.append(p)
        state = 'tba'
        sa = sb = None
        if m and m.state in DONE:
            state = 'ft'
        elif m and m.state in LIVE:
            state = 'live'
        elif m and m.state in REVIEW:
            state = 'review'
        elif m and n.participant1_id and n.participant2_id:
            state = 'up'
        if m and state in ('ft', 'live', 'review'):
            sa, sb = m.participant1_score, m.participant2_score
            if m.participant1_id and m.participant1_id == n.participant2_id:
                sa, sb = sb, sa
        end = ''
        if m and state == 'ft':  # how a level knockout match was settled (TOC result form, TCR-17)
            fs = (m.lobby_info or {}).get('football_stats') if isinstance(m.lobby_info, dict) else None
            fs = fs if isinstance(fs, dict) else {}
            if fs.get('decided_by') == 'pens' or fs.get('has_penalties'):
                pa, pb = (fs.get('team1') or {}).get('penalties'), (fs.get('team2') or {}).get('penalties')
                if m.participant1_id and m.participant1_id == n.participant2_id:
                    pa, pb = pb, pa
                end = f'Pens {pa}–{pb}' if pa is not None and pb is not None else 'Penalties'
            elif fs.get('decided_by') == 'aet':
                end = 'After extra time'
        win_id = n.winner_id or (m.winner_id if m and state == 'ft' else None)
        win = 1 if win_id and win_id == n.participant1_id else 2 if win_id and win_id == n.participant2_id else 0
        return {'kind': 'match', 'id': f'n{n.id}', 'w': weight(n), 'code': codes.get(n.id, ''), 'state': state,
                'when': _when(m.scheduled_time if m else plan.get(n.id)), 'at': _iso(m.scheduled_time if m else plan.get(n.id)),
                'bo': f"BO{getattr(m, 'best_of', None) or 1}",
                'a': slots[0], 'b': slots[1], 'sa': sa, 'sb': sb, 'win': win, 'href': href(m), 'mid': m.id if m else None,
                'end': end or (finished if state == 'ft' else '')}

    items = {n.id: item(n) for lst in order.values() for n in lst}
    for n in main:  # where each winner goes, for the Matches view
        it = items[n.id]
        if it['kind'] != 'match':
            continue
        parent = next((p for p in main if p.id == n.parent_node_id), None)
        if parent is None:
            it['next'] = f'Champion wins {prize}' if prize else 'Winner is the champion'
            continue
        pc = codes.get(parent.id, 'the next round')
        place = 'the Final' if pc == 'Final' else pc
        winner = it['a'] if it['win'] == 1 else it['b'] if it['win'] == 2 else None
        other_id = parent.participant2_id if (n.parent_slot or 1) == 1 else parent.participant1_id
        other = items[parent.id]['b' if (n.parent_slot or 1) == 1 else 'a'] if other_id else None
        who = winner['name'] if winner else 'Winner'
        if other and other.get('name') and not winner:
            seed = f" ({other['seed']})" if other.get('seed') else ''
            it['next'] = f"{who} plays {other['name']}{seed} in {place}"
        else:
            it['next'] = f'{who} goes to {place}'

    rounds, opened = [], False
    for rn in range(1, rounds_total + 1):
        col = [items[n.id] for n in order.get(rn, [])]
        ms = [c for c in col if c['kind'] == 'match']
        if not col:
            continue
        done = ms and all(c['state'] == 'ft' for c in ms)
        live = any(c['state'] == 'live' for c in ms)
        status = 'done' if done else 'live' if live else ('up' if opened else 'now')
        opened = opened or not done
        byes = sum(1 for p in order.get(rn, []) for k in kids.get(p.id, []) if k.is_bye)
        meta = f"{len(ms)} {'match' if len(ms) == 1 else 'matches'}"
        if byes:
            meta = 'Group winners join' if tournament.format == 'group_playoff' else f"{byes} seeded {'teams' if is_team else 'players'} join"
        name = names[rn][0]
        short = {'Playoff Round': 'Playoff', 'Quarter-finals': 'QF', 'Semi-finals': 'Semis'}.get(name, name.replace('Round of ', 'R'))
        rounds.append({'n': rn, 'name': name, 'short': short, 'status': status, 'meta': meta, 'items': col})

    edges = []
    for n in main:
        if not n.parent_node_id:
            continue
        it = items[n.id]
        if it['kind'] == 'bye':
            hot = (it['p'] or {}).get('name', '')
        else:
            w = it['a'] if it['win'] == 1 else it['b'] if it['win'] == 2 else None
            hot = w['name'] if w else ''
        edges.append([it['id'], f'n{n.parent_node_id}', max((n.parent_slot or 1) - 1, 0), hot, it['kind']])

    fin = items[final.id]
    champion = fin['a'] if fin['win'] == 1 else fin['b'] if fin['win'] == 2 else None
    lede = ''
    if seeds:
        lede = 'Seeds show group and finishing place: A1 is the Group A winner.'
        if any(c['kind'] == 'bye' for c in items.values()):
            lede = 'Group winners skip the first round and wait in the next one. ' + lede
    third_item = dict(item(third), code='Third place') if third is not None and not third.is_bye else None
    if third_item is None and _third_place_on(tournament, bracket):
        # Created only when both Semi-finals finish; show the slot (and its planned time) before that.
        semis = [n for n in order.get(rounds_total - 1, []) if not n.is_bye]
        sides = [{'tbd': f"Loser of {codes.get(n.id, 'SF')}"} for n in semis[:2]]
        while len(sides) < 2:
            sides.append({'tbd': 'To be decided'})
        third_item = {'kind': 'match', 'id': 'third', 'w': 1, 'code': 'Third place', 'state': 'tba',
                      'when': _when(knockout_plan.planned_third(tournament)),
                      'at': _iso(knockout_plan.planned_third(tournament)), 'bo': 'BO1',
                      'a': sides[0], 'b': sides[1], 'sa': None, 'sb': None, 'win': 0, 'href': '', 'mid': None,
                      'next': 'Winner takes third place'}
    return {
        'rounds': rounds, 'edges': edges, 'champion': champion, 'prize': prize, 'lede': lede,
        'third': third_item, 'unit': 'team' if is_team else 'player',
    }


def _third_place_on(tournament, bracket):
    from apps.tournaments.services.bracket_service import BracketService
    try:
        return BracketService._bronze_match_enabled(tournament, bracket)
    except Exception:
        return False


def match_codes(tournament):
    """{match_id: code} with the codes the bracket draws (P1..P4, QF1.., Final), for other pages."""
    vm = build(tournament)
    if not vm:
        return {}
    items = [i for r in vm['rounds'] for i in r['items']] + ([vm['third']] if vm.get('third') else [])
    return {i['mid']: i['code'] for i in items if i.get('kind') == 'match' and i.get('mid') and i.get('code')}
