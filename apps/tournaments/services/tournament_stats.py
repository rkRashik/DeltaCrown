"""Tournament leaders, Golden Boot, Player of the Match, form guide and head-to-head (TCR-18, TCR-19).

Boards depend on the game: football games (eFootball, EA FC) get scorer, defence and full-time stat boards; other
two-sided games get wins, win rate and score boards in their own unit (maps, games, points). Battle royale events
rank by placement elsewhere and get no Stats tab. Organizers choose which boards show (``competition_display``).

Results-based boards come from confirmed scores. Stat boards come from the full-time stats entered in the TOC or
submitted by players (``match.lobby_info['football_stats']``). Shoot-out goals never count as goals.
"""
from django.db.models import Q
from django.urls import reverse

FOOTBALL_SLUGS = {'efootball', 'pes', 'fifa', 'fc', 'eafc', 'ea-fc', 'ea-sports-fc', 'fc24', 'fc25', 'fc26', 'football'}
TOP = 5
DONE = ('completed', 'forfeit')

# key: (title, unit, minimum matches to qualify, lower is better, source, icon)
FOOTBALL_BOARDS = {
    'goals': ('Top scorer', 'goals', 0, False, 'result', 'goal'),
    'wins': ('Most wins', 'wins', 0, False, 'result', 'trophy'),
    'clean_sheets': ('Clean sheets', 'clean sheets', 0, False, 'result', 'shield'),
    'best_defence': ('Best defence', 'conceded a match', 2, True, 'result', 'shield-check'),
    'shots': ('Shots', 'shots', 0, False, 'stats', 'crosshair'),
    'shots_on_target': ('Shots on target', 'on target', 0, False, 'stats', 'target'),
    'passes_completed': ('Successful passes', 'passes', 0, False, 'stats', 'route'),
    'pass_accuracy': ('Pass accuracy', '%', 2, False, 'stats', 'percent'),
    'possession': ('Average possession', '%', 2, False, 'stats', 'chart-pie'),
    'crosses': ('Crosses', 'crosses', 0, False, 'stats', 'move-up-right'),
    'corner_kicks': ('Corner kicks', 'corners', 0, False, 'stats', 'flag-triangle-right'),
    'interceptions': ('Interceptions', 'interceptions', 0, False, 'stats', 'scissors'),
    'tackles': ('Tackles', 'tackles', 0, False, 'stats', 'footprints'),
    'saves': ('Saves', 'saves', 0, False, 'stats', 'hand'),
    'fair_play': ('Fair play', 'fouls a match', 2, True, 'stats', 'scale'),
}
# Filter chips on the Stats tab; boards not listed (other games) sit under "Results".
BOARD_GROUP = {'clean_sheets': 'Defence', 'best_defence': 'Defence', 'interceptions': 'Defence', 'tackles': 'Defence',
               'saves': 'Defence', 'shots': 'Attack', 'shots_on_target': 'Attack', 'crosses': 'Attack',
               'corner_kicks': 'Attack', 'passes_completed': 'Passing', 'pass_accuracy': 'Passing',
               'possession': 'Passing', 'fair_play': 'Discipline'}
# What a board's number means, when the title alone does not say it; other boards read "N ranked".
CAPTIONS = {'best_defence': 'Goals conceded per match', 'fair_play': 'Fouls per match',
            'pass_accuracy': 'Share of passes completed', 'possession': 'Average per match',
            'win_rate': 'Share of matches won', 'score_diff': 'Scored minus conceded'}
SUMMED = ('shots', 'shots_on_target', 'passes_attempted', 'passes_completed', 'crosses', 'corner_kicks',
          'interceptions', 'tackles', 'saves', 'fouls')
SCORE_UNITS = {'fps': 'maps', 'moba': 'games', 'vs': 'points', 'sport': 'goals'}


def is_football(tournament):
    game = getattr(tournament, 'game', None)
    slug = str(getattr(game, 'slug', '') or '').lower()
    return slug in FOOTBALL_SLUGS  # not the SPORTS category: Rocket League is there too


def _kind(tournament):
    from apps.tournaments.views.detail_page import tournament_kind
    try:
        return tournament_kind(tournament)
    except Exception:
        return 'vs'


def _boards(tournament):
    if getattr(tournament, 'format', '') == 'battle_royale':
        return {}
    if is_football(tournament):
        return FOOTBALL_BOARDS
    unit = SCORE_UNITS.get(_kind(tournament), 'points')
    return {
        'wins': ('Most wins', 'wins', 0, False, 'result', 'trophy'),
        'win_rate': ('Win rate', '%', 2, False, 'result', 'percent'),
        'goals': (f"Most {unit} {'scored' if unit == 'goals' else 'won'}", unit, 0, False, 'result', 'swords'),
        'score_diff': (f'Best {unit} difference', unit, 0, False, 'result', 'trending-up'),
    }


def board_catalog(tournament):
    """Every board this event's game can show, in display order (the TOC picker)."""
    return [{'key': k, 'title': v[0], 'icon': v[5], 'source': v[4]} for k, v in _boards(tournament).items()]


def _num(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _stats(m):
    fs = (m.lobby_info or {}).get('football_stats') if isinstance(m.lobby_info, dict) else None
    return fs if isinstance(fs, dict) else {}


def _winner(m):
    if m.winner_id:
        return m.winner_id
    a, b = m.participant1_score or 0, m.participant2_score or 0
    return m.participant1_id if a > b else m.participant2_id if b > a else None


def _identities(tournament, pids, viewer_ids=()):
    from apps.tournaments.services.participant_identity import ParticipantIdentityService
    try:
        idents = ParticipantIdentityService.for_match_participants(tournament, list(pids))
    except Exception:  # names fall back to the ones stored on the match
        idents = {}
    viewer_ids = {int(v) for v in viewer_ids or () if str(v).isdigit()}

    def person(pid, fallback=''):
        ident = idents.get(pid) or {}
        return {'id': pid, 'name': ident.get('name') or fallback or 'Player',
                'img': ident.get('logo_url') or ident.get('avatar_url') or '', 'me': pid in viewer_ids}
    return person


def build(tournament, *, viewer_ids=(), boards_filter=True):
    """The Stats tab model, or None when the event has no two-sided matches (battle royale)."""
    from apps.tournaments.models import Match
    from apps.tournaments.services import competition_display

    catalog = _boards(tournament)
    if not catalog:
        return None
    football = catalog is FOOTBALL_BOARDS
    enabled = competition_display.stats_settings(tournament)['boards'] if boards_filter else None
    matches = list(
        Match.objects.filter(tournament=tournament, is_deleted=False, state='completed',
                             participant1_id__isnull=False, participant2_id__isnull=False)
        .only('id', 'participant1_id', 'participant2_id', 'participant1_name', 'participant2_name',
              'participant1_score', 'participant2_score', 'winner_id', 'lobby_info')
    )
    rows, records = {}, []
    totals = {'matches': len(matches), 'goals': 0, 'shootouts': 0, 'extra_time': 0, 'with_stats': 0}

    def row(pid, name):
        return rows.setdefault(pid, {'id': pid, 'fallback': name, 'played': 0, 'wins': 0, 'goals': 0, 'conceded': 0,
                                     'clean_sheets': 0, 'stat_matches': 0, 'possession_sum': 0,
                                     'possession_n': 0, 'acc_done': 0, 'acc_att': 0, **{k: 0 for k in SUMMED}})

    for m in matches:
        g1, g2 = m.participant1_score or 0, m.participant2_score or 0
        fs = _stats(m)
        totals['goals'] += g1 + g2
        if fs.get('decided_by') == 'pens' or fs.get('has_penalties'):
            totals['shootouts'] += 1
        elif fs.get('decided_by') == 'aet':
            totals['extra_time'] += 1
        win_id = _winner(m)
        recorded = False
        for pid, name, scored, against, team in ((m.participant1_id, m.participant1_name, g1, g2, fs.get('team1')),
                                                 (m.participant2_id, m.participant2_name, g2, g1, fs.get('team2'))):
            r = row(pid, name)
            r['played'] += 1
            r['wins'] += 1 if win_id == pid else 0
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
                # Pass accuracy only from matches that give both numbers (or the % itself), so a match
                # with completed passes but no attempts cannot push the share past 100.
                done, att, pct = got.get('passes_completed'), got.get('passes_attempted'), _num(team.get('pass_accuracy_pct'))
                if done and att:
                    r['acc_done'] += min(done, att)
                    r['acc_att'] += att
                elif done and pct and 0 < pct <= 100:
                    r['acc_done'] += done
                    r['acc_att'] += done * 100 / pct
                poss = _num(team.get('possession_pct'))
                if poss:
                    r['possession_sum'] += poss
                    r['possession_n'] += 1
        totals['with_stats'] += 1 if recorded else 0
        records.append((m, g1, g2))

    unit = 'goals' if football else SCORE_UNITS.get(_kind(tournament), 'points')
    totals['goals_per_match'] = f"{totals['goals'] / totals['matches']:.1f}" if matches else '0'
    model = {'football': football, 'unit': unit, 'totals': totals, 'featured': None, 'boards': [], 'records': [], 'groups': []}
    if not matches:
        return model
    person = _identities(tournament, rows, viewer_ids)

    def value(r, key):
        if key == 'pass_accuracy':
            return min(100, round(r['acc_done'] * 100 / r['acc_att'])) if r['acc_att'] else None
        if key == 'possession':
            return round(r['possession_sum'] / r['possession_n']) if r['possession_n'] else None
        if key == 'win_rate':
            return round(r['wins'] * 100 / r['played']) if r['played'] else None
        if key == 'score_diff':
            return r['goals'] - r['conceded']
        if key == 'best_defence':
            return round(r['conceded'] / r['played'], 1) if r['played'] else None
        if key == 'fair_play':
            return round(r['fouls'] / r['stat_matches'], 1) if r['stat_matches'] else None
        return r[key]

    for key, (title, board_unit, min_matches, lower, source, icon) in catalog.items():
        if enabled is not None and key not in enabled:
            continue
        stat_based = source == 'stats'
        if key == 'fair_play':
            pool = [r for r in rows.values() if r['fouls'] or r['stat_matches']]
        else:
            pool = list(rows.values())
        ranked = []
        for r in pool:
            n = r['stat_matches'] if stat_based else r['played']
            if n < max(1, min_matches):
                continue
            v = value(r, key)
            if v is None or (not lower and v <= 0):
                continue
            ranked.append((v, r))
        if not ranked:
            continue
        # Best first; ties go to whoever needed fewer matches.
        ranked.sort(key=lambda vr: ((vr[0] if lower else -vr[0]), vr[1]['stat_matches' if stat_based else 'played']))
        best = ranked[0][0]
        entries = []
        rank = 0
        for i, (v, r) in enumerate(ranked):
            if i == 0 or v != ranked[i - 1][0]:
                rank = i + 1  # level players share a rank: 1, 1, 3
            n = r['stat_matches'] if stat_based else r['played']
            share = (round(best * 100 / v) if v else 100) if lower else (round(v * 100 / best) if best else 0)
            shown = f'{v}%' if board_unit == '%' else (f'+{v}' if key == 'score_diff' else str(v))
            entries.append({**person(r['id'], r['fallback']), 'rank': rank, 'value': v, 'display': shown,
                            'share': max(min(share, 100), 4), 'sub': f"{n} match{'es' if n != 1 else ''}"})
        note = (f'At least {min_matches} matches' + (' with stats' if stat_based else '')) if min_matches > 1 else ''
        caption = ' · '.join(x for x in (CAPTIONS.get(key) or f'{len(entries)} ranked', note.lower()) if x)
        model['boards'].append({'key': key, 'title': title, 'unit': '' if board_unit == '%' else board_unit,
                                'icon': icon, 'rows': entries[:TOP], 'more': entries[TOP:], 'count': len(entries),
                                'note': note, 'caption': caption, 'lower': lower, 'group': BOARD_GROUP.get(key, 'Results'),
                                'rate': min_matches > 1 or board_unit == '%'})

    slug = tournament.slug

    def record(label, m, g1, g2):
        a, b = person(m.participant1_id, m.participant1_name), person(m.participant2_id, m.participant2_name)
        return {'label': label, 'a': a['name'], 'b': b['name'], 'score': f'{g1}–{g2}',
                'href': reverse('tournaments:match_detail', args=[slug, m.id])}

    win = max(records, key=lambda x: (abs(x[1] - x[2]), x[1] + x[2]))
    if win[1] != win[2]:
        model['records'].append(record('Biggest win', *win))
    most = max(records, key=lambda x: (x[1] + x[2], abs(x[1] - x[2])))
    if most[1] + most[2] and most is not win:
        model['records'].append(record(f'Most {unit} in a match', *most))

    if model['boards'] and model['boards'][0]['key'] == 'goals':
        model['featured'] = model['boards'].pop(0)
    groups = []
    for b in model['boards']:
        if b['group'] not in groups:
            groups.append(b['group'])
    model['groups'] = groups if len(groups) > 1 else []
    return model


def share_payload(tournament, model, *, url=''):
    """What the share-image card needs for every board on the page (ol-share-card.js)."""
    if not model:
        return None
    boards = ([model['featured']] if model.get('featured') else []) + list(model.get('boards') or [])
    game = getattr(tournament, 'game', None)
    return {
        'event': tournament.name, 'game': getattr(game, 'display_name', '') or getattr(game, 'name', '') or '',
        'url': url, 'football': model.get('football', False),
        'boards': {b['key']: {'title': 'Golden Boot race' if b is model.get('featured') and model.get('football')
                              else b['title'], 'unit': b['unit'], 'note': b.get('note') or '', 'lower': b.get('lower', False),
                              'rows': [{'rank': r['rank'], 'name': r['name'], 'value': r['display'], 'sub': r['sub'],
                                        'img': r['img']} for r in (b['rows'] + b['more'])[:10]]}
                   for b in boards},
    }


# ── Golden Boot and Player of the Match (Detail and Hub overview cards) ───────────────────────────────

def golden_boot(tournament, model=None):
    """Leader of the scorer board (most wins for other games): {title, person, value, unit, sub, chase} or None."""
    model = model if model is not None else build(tournament, boards_filter=False)
    if not model or not model['totals']['matches']:
        return None
    board = model['featured'] if model['football'] else next(
        (b for b in model['boards'] if b['key'] == 'wins'), None)
    if not board or not board['rows']:
        return None
    lead = board['rows'][0]
    runner = board['rows'][1] if len(board['rows']) > 1 else None
    return {'title': 'Golden Boot' if model['football'] else 'Top performer', 'person': lead,
            'value': lead['display'], 'unit': board['unit'], 'sub': lead['sub'],
            'chase': f"Next: {runner['name']}, {runner['display']}" if runner else ''}


def player_of_the_match(tournament, match):
    """The organizer's pick (``lobby_info['potm']`` = 1 or 2), else the winner, with a short stat line."""
    if match is None or match.state not in DONE or not (match.participant1_id and match.participant2_id):
        return None
    info = match.lobby_info if isinstance(match.lobby_info, dict) else {}
    side = info.get('potm') if info.get('potm') in (1, 2) else None
    picked = side is not None
    if side is None:
        win = _winner(match)
        side = 1 if win == match.participant1_id else 2 if win == match.participant2_id else None
    if side is None:
        return None
    pid = match.participant1_id if side == 1 else match.participant2_id
    person = _identities(tournament, [pid])(pid, match.participant1_name if side == 1 else match.participant2_name)
    team = _stats(match).get(f'team{side}') or {}
    bits = []
    for key, label in (('shots_on_target', 'on target'), ('pass_accuracy_pct', '% passing'),
                       ('possession_pct', '% possession'), ('tackles', 'tackles')):
        v = _num(team.get(key))
        if v is not None:
            bits.append(f'{v}{label}' if label.startswith('%') else f'{v} {label}')
    other = _identities(tournament, [match.participant2_id if side == 1 else match.participant1_id])(
        match.participant2_id if side == 1 else match.participant1_id,
        match.participant2_name if side == 1 else match.participant1_name)
    mine, theirs = ((match.participant1_score or 0, match.participant2_score or 0) if side == 1
                    else (match.participant2_score or 0, match.participant1_score or 0))
    return {'person': person, 'picked': picked, 'line': ' · '.join(bits[:3]), 'score': f'{mine}–{theirs}',
            'vs': other['name'], 'side': side,
            'href': reverse('tournaments:match_detail', args=[tournament.slug, match.id])}


def latest_player_of_the_match(tournament):
    from apps.tournaments.models import Match
    m = (Match.objects.filter(tournament=tournament, is_deleted=False, state__in=DONE,
                              participant1_id__isnull=False, participant2_id__isnull=False)
         .order_by('-completed_at', '-id').first())
    return player_of_the_match(tournament, m)


# ── Form guide and head-to-head (match pages) ────────────────────────────────────────────────────────

def _history_scope(tournament):
    """Finished matches between the same kind of participant (users or teams) in the same game, platform-wide."""
    from apps.tournaments.models import Match
    return Match.objects.filter(
        is_deleted=False, state__in=DONE, tournament__game_id=tournament.game_id,
        tournament__participation_type=tournament.participation_type,
    )


def form_guide(tournament, pid, *, before=None, n=5):
    """Last ``n`` results for a participant, newest first: [{'r': 'W'|'D'|'L', 'score', 'vs', 'href'}]."""
    if not pid:
        return []
    qs = _history_scope(tournament).filter(Q(participant1_id=pid) | Q(participant2_id=pid))
    if before is not None:
        qs = qs.exclude(pk=before.pk)
        if before.completed_at:
            qs = qs.filter(completed_at__lt=before.completed_at)
    out = []
    for m in qs.select_related('tournament').order_by('-completed_at', '-id')[:n]:
        mine, theirs = ((m.participant1_score or 0, m.participant2_score or 0) if m.participant1_id == pid
                        else (m.participant2_score or 0, m.participant1_score or 0))
        win = _winner(m)
        out.append({'r': 'W' if win == pid else 'L' if win else 'D', 'score': f'{mine}–{theirs}',
                    'vs': (m.participant2_name if m.participant1_id == pid else m.participant1_name) or 'Opponent',
                    'href': reverse('tournaments:match_detail', args=[m.tournament.slug, m.id])})
    return out


def head_to_head(tournament, a, b, *, exclude=None, n=5):
    """Every finished meeting of ``a`` and ``b`` in this game: wins each, draws and the latest ``n`` meetings."""
    if not (a and b):
        return None
    qs = _history_scope(tournament).filter(
        Q(participant1_id=a, participant2_id=b) | Q(participant1_id=b, participant2_id=a))
    if exclude is not None:
        qs = qs.exclude(pk=exclude.pk)
    tally = {'a_wins': 0, 'b_wins': 0, 'draws': 0}
    rows = []
    meetings = list(qs.select_related('tournament').order_by('-completed_at', '-id'))
    for m in meetings:
        win = _winner(m)
        tally['a_wins' if win == a else 'b_wins' if win == b else 'draws'] += 1
        sa, sb = ((m.participant1_score or 0, m.participant2_score or 0) if m.participant1_id == a
                  else (m.participant2_score or 0, m.participant1_score or 0))
        if len(rows) < n:
            rows.append({'score': f'{sa}–{sb}', 'event': m.tournament.name, 'when': m.completed_at,
                         'r': 'a' if win == a else 'b' if win == b else 'd',
                         'href': reverse('tournaments:match_detail', args=[m.tournament.slug, m.id])})
    return {**tally, 'total': len(meetings), 'meetings': rows}
