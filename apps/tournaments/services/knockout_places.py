"""Who is still in the knockout, who is out and where, read from the bracket (single and double elimination)."""

import re

from apps.tournaments.models.bracket import BracketNode
from apps.tournaments.services import bracket_view_model
from apps.tournaments.services.participant_identity import ParticipantIdentityService
from apps.tournaments.services.round_naming import double_elim_node_label


def build(tournament, groups=(), vm=None):
    """{'steps': [...], 'places': [...]} or None without a bracket. `groups` are the rows of get_standings().

    places: sections from the champion down, each {'title', 'kind', 'people': [{'name', 'image', 'seed', 'note'}]}.
    steps: how many play in each round (single elimination only)."""
    nodes = list(BracketNode.objects.filter(bracket__tournament=tournament, is_bye=False)
                 .select_related('match', 'bracket').order_by('round_number', 'match_number_in_round'))
    waiting = BracketNode.objects.filter(bracket__tournament=tournament, is_bye=True).values_list('participant1_id', 'participant2_id')
    if not nodes:
        return None
    structure = nodes[0].bracket.bracket_structure or {}
    lives = 2 if tournament.format == tournament.DOUBLE_ELIM else 1
    items = {i['id']: i for r in (vm or {}).get('rounds', []) for i in r['items']}
    rounds = {r['n']: r['name'] for r in (vm or {}).get('rounds', [])}
    if (vm or {}).get('third'):
        items[vm['third']['id']] = vm['third']

    ids = {pid for n in nodes for pid in (n.participant1_id, n.participant2_id) if pid} | {pid for pair in waiting for pid in pair if pid}
    table = [row for group in groups for row in group['standings']]
    group_ids = {row['team_id'] or row['user_id'] for row in table}
    people = ParticipantIdentityService.for_match_participants(tournament, ids | group_ids)
    seeds = {p['id']: p['seed'] for i in items.values() for p in (i.get('a'), i.get('b'), i.get('p')) if p and p.get('id')}

    def label(node):
        if lives == 1:
            return rounds.get(node.round_number, '')
        short = double_elim_node_label(node.bracket_type, node.round_number, structure)  # "LB R2", "WB Semifinal"
        return re.sub(r'\bR(\d+)', r'round \1', short.replace('WB', 'Upper bracket').replace('LB', 'Lower bracket')).replace('Final', 'final').replace('Semi', 'semi-').replace('Quarter', 'quarter-')

    def won_by(node):
        match = node.match
        return node.winner_id or (match.winner_id if match and match.state in bracket_view_model.DONE else None)

    def other(node, pid):
        return node.participant2_id if node.participant1_id == pid else node.participant1_id

    def name(pid):
        return (people.get(pid) or {}).get('name') or 'an opponent to be decided'

    lost, ahead, third = {}, {}, None
    for node in nodes:
        both = node.participant1_id and node.participant2_id
        if node.bracket_type == BracketNode.THIRD_PLACE:
            third = node
        elif won_by(node) and both:
            lost.setdefault(other(node, won_by(node)), []).append(node)
        if not won_by(node):
            for pid in filter(None, (node.participant1_id, node.participant2_id)):
                ahead.setdefault(pid, node)
    third_open = third is None and (vm or {}).get('third')  # made only after both semi-finals
    semis = max(rounds) - 1 if rounds else 0

    def result(node, pid):
        text = f"Lost to {name(other(node, pid))}"
        match = node.match
        if match and match.participant1_score is not None and match.participant2_score is not None:
            mine, theirs = match.participant1_score, match.participant2_score
            if match.participant1_id != pid:
                mine, theirs = theirs, mine
            end = (items.get(f'n{node.id}') or {}).get('end') or ''
            pens = re.fullmatch(r'Pens (\d+)–(\d+)', end)
            if pens:  # the loser's number first, like the score
                end = '{}–{} on penalties'.format(*sorted(pens.groups(), key=int))
            text += f" {mine}–{theirs}" + (f", {end[0].lower()}{end[1:]}" if end else '')
        return text

    def coming(pid):
        node = ahead.get(pid)
        if node is None:
            last = next((n for n in reversed(nodes) if won_by(n) == pid), None)
            return (items.get(f'n{last.id}') or {}).get('next') or 'Waiting for the next match' if last else 'Waiting for the next match'
        item = items.get(f'n{node.id}') or {}
        rival = other(node, pid)
        against = name(rival) if rival else next((s['tbd'] for s in (item.get('a'), item.get('b')) if s and s.get('tbd')), name(None))
        return ', '.join(filter(None, [f"{item.get('code') or label(node)} against {against[0].lower() + against[1:] if against.startswith('Winner of') else against}", '' if 'TBA' in (item.get('when') or '') else item.get('when')]))

    def person(pid, note=''):
        who = people.get(pid) or {}
        return {'name': who.get('name') or '', 'image': who.get('image_url') or '', 'seed': seeds.get(pid, ''), 'note': note}

    final = max((n for n in nodes if n.bracket_type == BracketNode.MAIN), key=lambda n: n.round_number)
    champion = won_by(final)
    beaten = other(final, champion) if champion else None
    decided = beaten is not None and len(lost.get(beaten, [])) >= lives
    placed, places = set(), []

    def add(title, kind, rows):
        if rows:
            places.append({'title': title, 'kind': kind, 'people': rows})

    if decided:
        add('Champion', 'champion', [person(champion, f'Beat {name(beaten)} in the final')])
        add('Runner-up', 'medal', [person(beaten, result(final, beaten))])
        placed |= {champion, beaten}
    if third is not None and won_by(third):
        fourth = other(third, won_by(third))
        add('Third place', 'medal', [person(won_by(third), f'Beat {name(fourth)}')])
        add('Fourth place', 'out', [person(fourth, result(third, fourth))])
        placed |= {won_by(third), fourth}

    still, out = [], {}
    for pid in ids - placed:
        losses = lost.get(pid, [])
        for_third = third is not None and pid in (third.participant1_id, third.participant2_id) or (
            third_open and losses and losses[-1].round_number == semis)
        if len(losses) < lives or for_third:
            still.append((ahead[pid].round_number if pid in ahead else 0, person(pid, 'Plays for third place' if for_third else coming(pid))))
        else:
            out.setdefault(losses[-1], []).append(person(pid, result(losses[-1], pid)))
    add('Still in', 'in', [row for _, row in sorted(still, key=lambda item: (-item[0], item[1]['name'].lower()))])

    sections = {}
    for node in reversed(nodes):  # the later the round, the higher the place
        if node in out:
            sections.setdefault(label(node), []).extend(out[node])
    for i, (title, rows) in enumerate(sections.items()):
        if lives == 2 and decided and i < 2 and len(rows) == 1:  # the lower bracket plays these places out
            add(('Third place', 'Fourth place')[i], ('medal', 'out')[i], rows)
        else:
            add(f'Out in the {title.lower()}', 'out', rows)
    add('Out in the groups', 'out', [{**person(row['team_id'] or row['user_id'], ''), 'note': f"{group['group_name']}, place {row['rank']}"}
                                     for group in groups for row in group['standings'] if (row['team_id'] or row['user_id']) not in ids])

    steps = [{'title': 'Groups', 'count': len(table), 'state': 'done'}] if table and vm else []
    for r in (vm or {}).get('rounds', []):
        count = sum(1 if i['kind'] == 'bye' else 2 for i in r['items'])
        steps.append({'title': r['name'], 'count': count, 'state': r['status']})
    if steps:
        steps.append({'title': 'Champion', 'count': 1, 'state': 'done' if decided else 'up'})
    return {'steps': steps, 'places': places}
