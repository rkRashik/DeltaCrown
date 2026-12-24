"""Tournament leaders for football games (eFootball, EA FC): the Hub Stats tab (TCR-18).

Goals, clean sheets and records come from confirmed scores. Shots, passes, tackles and the rest come from the
full-time stats organizers enter in the TOC (``match.lobby_info['football_stats']``), so a leader board only
appears once some matches have them. Shoot-out goals never count as goals.
"""
from django.urls import reverse

FOOTBALL_SLUGS = {'efootball', 'pes', 'fifa', 'fc', 'eafc', 'ea-fc', 'ea-sports-fc', 'fc24', 'fc25', 'fc26', 'football'}
TOP = 5

# key, title, unit, minimum matches with stats to qualify (rates need a fair sample)
BOARDS = (
    ('goals', 'Top scorer', 'goals', 0),
    ('shots_on_target', 'Shots on target', 'on target', 0),
    ('passes_completed', 'Successful passes', 'passes', 0),
    ('pass_accuracy', 'Pass accuracy', '%', 2),
    ('possession', 'Average possession', '%', 2),
    ('interceptions', 'Interceptions', 'interceptions', 0),
    ('tackles', 'Tackles', 'tackles', 0),
    ('saves', 'Saves', 'saves', 0),
    ('clean_sheets', 'Clean sheets', 'clean sheets', 0),
)
SUMMED = ('shots', 'shots_on_target', 'passes_attempted', 'passes_completed', 'interceptions', 'tackles', 'saves')


def is_football(tournament):
    game = getattr(tournament, 'game', None)
    slug = str(getattr(game, 'slug', '') or '').lower()
    return slug in FOOTBALL_SLUGS or str(getattr(game, 'category', '') or '').upper() == 'SPORTS'


def _num(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def build(tournament, *, viewer_ids=()):
    """Return the Stats tab model, or None when the game is not football."""
    from apps.tournaments.models import Match
    from apps.tournaments.services.participant_identity import ParticipantIdentityService

    if not is_football(tournament):
        return None
    matches = list(
        Match.objects.filter(tournament=tournament, is_deleted=False, state='completed',
                             participant1_id__isnull=False, participant2_id__isnull=False)
        .only('id', 'participant1_id', 'participant2_id', 'participant1_name', 'participant2_name',
              'participant1_score', 'participant2_score', 'lobby_info')
    )
    rows, records = {}, []
    totals = {'matches': len(matches), 'goals': 0, 'shootouts': 0, 'extra_time': 0, 'with_stats': 0}

    def row(pid, name):
        return rows.setdefault(pid, {'id': pid, 'fallback': name, 'played': 0, 'goals': 0, 'conceded': 0,
                                     'clean_sheets': 0, 'stat_matches': 0, 'possession_sum': 0,
                                     'possession_n': 0, **{k: 0 for k in SUMMED}})

    for m in matches:
        g1, g2 = m.participant1_score or 0, m.participant2_score or 0
        fs = (m.lobby_info or {}).get('football_stats') if isinstance(m.lobby_info, dict) else None
        fs = fs if isinstance(fs, dict) else {}
        totals['goals'] += g1 + g2
        if fs.get('decided_by') == 'pens' or fs.get('has_penalties'):
            totals['shootouts'] += 1
        elif fs.get('decided_by') == 'aet':
            totals['extra_time'] += 1
        sides = ((m.participant1_id, m.participant1_name, g1, g2, fs.get('team1')),
                 (m.participant2_id, m.participant2_name, g2, g1, fs.get('team2')))
        recorded = False
        for pid, name, scored, against, team in sides:
            r = row(pid, name)
            r['played'] += 1
            r['goals'] += scored
            r['conceded'] += against
            r['clean_sheets'] += 1 if against == 0 else 0
            team = team if isinstance(team, dict) else {}
            got = {k: _num(team.get(k)) for k in SUMMED}
            if any(v for v in got.values()):
                recorded = True
                r['stat_matches'] += 1
                for k, v in got.items():
                    r[k] += v or 0
                poss = _num(team.get('possession_pct'))
                if poss:
                    r['possession_sum'] += poss
                    r['possession_n'] += 1
        totals['with_stats'] += 1 if recorded else 0
        records.append((m, g1, g2))

    if not matches:
        return {'totals': totals, 'boards': [], 'records': [], 'featured': None}

    idents = {}
    try:
        idents = ParticipantIdentityService.for_match_participants(tournament, list(rows))
    except Exception:  # names fall back to the ones stored on the match
        idents = {}
    viewer_ids = {int(v) for v in viewer_ids or () if str(v).isdigit()}

    def person(pid):
        ident = idents.get(pid) or {}
        r = rows[pid]
        return {'name': ident.get('name') or r['fallback'] or 'Player',
                'img': ident.get('logo_url') or ident.get('avatar_url') or '', 'me': pid in viewer_ids}

    def value(r, key):
        if key == 'pass_accuracy':
            return round(r['passes_completed'] * 100 / r['passes_attempted']) if r['passes_attempted'] else None
        if key == 'possession':
            return round(r['possession_sum'] / r['possession_n']) if r['possession_n'] else None
        return r[key]

    boards = []
    for key, title, unit, min_matches in BOARDS:
        stat_based = key not in ('goals', 'clean_sheets')
        ranked = []
        for r in rows.values():
            if stat_based and r['stat_matches'] < max(1, min_matches):
                continue
            v = value(r, key)
            if v:
                ranked.append((v, r))
        if not ranked:
            continue
        # Ties go to whoever needed fewer matches.
        ranked.sort(key=lambda vr: (-vr[0], vr[1]['stat_matches' if stat_based else 'played']))
        best = ranked[0][0]
        entries = []
        for i, (v, r) in enumerate(ranked[:TOP]):
            n = r['stat_matches'] if stat_based else r['played']
            entries.append({**person(r['id']), 'rank': i + 1, 'value': v,
                            'display': f'{v}%' if unit == '%' else str(v),
                            'share': round(v * 100 / best) if best else 0,
                            'sub': f"{n} match{'es' if n != 1 else ''}"})
        boards.append({'key': key, 'title': title, 'unit': '' if unit == '%' else unit, 'rows': entries,
                       'note': f'At least {min_matches} matches with stats' if min_matches > 1 else ''})

    slug = tournament.slug

    def record(label, m, g1, g2):
        a, b = person(m.participant1_id), person(m.participant2_id)
        return {'label': label, 'a': a['name'], 'b': b['name'], 'score': f'{g1}–{g2}',
                'href': reverse('tournaments:match_detail', args=[slug, m.id])}

    out_records = []
    win = max(records, key=lambda x: (abs(x[1] - x[2]), x[1] + x[2]))
    if win[1] != win[2]:
        out_records.append(record('Biggest win', *win))
    most = max(records, key=lambda x: (x[1] + x[2], abs(x[1] - x[2])))
    if most[1] + most[2] and most is not win:
        out_records.append(record('Most goals in a match', *most))

    totals['goals_per_match'] = f"{totals['goals'] / totals['matches']:.1f}"
    featured = boards[0] if boards and boards[0]['key'] == 'goals' else None
    return {'totals': totals, 'featured': featured,
            'boards': [b for b in boards if b is not featured], 'records': out_records}
