"""Read the bracket a game made by itself (eFootball Custom Tournament) from a screenshot (TCR-42).

Only suggests: the organizer checks the names and scores, then saves them with the normal forms. The picture is not stored.
"""
from apps.tournaments.models import Registration
from apps.tournaments.services.screenshot_utils import call_gemini_vision_json, name_similarity
from apps.user_profile.models import GameProfile

MAX_BYTES = 8 * 1024 * 1024
CLOSE_ENOUGH = 0.6

PROMPT = """This is a screenshot of a knockout tournament bracket inside the mobile football game eFootball.
Player names are user names; copy them exactly as written, in any script. Never invent or complete a name.

The players in this tournament may be called: {names}.
Use this list only to read unclear letters. Keep a name that is not on the list as it is on the screen.

List every match you can see, the first round first, each round from top to bottom (left half before right half when the
bracket has two sides). A match of a later round counts only when both of its player names are shown.
Scores are the goals of each player. A penalty shoot-out is often shown in brackets, like 2 (4) - 2 (3): then 4 and 3 are penalties.
Use null for anything that is not shown. A team badge or a rating number is not a score.

Return only this JSON:
{{"matches": [{{"round": 1, "player1": "name or null", "player2": "name or null", "score1": 0, "score2": 0, "penalties1": null, "penalties2": null}}]}}"""


def _aliases(tournament, names):
    """{participant id: every name this player may have in the game}"""
    found = {pid: {name} for pid, name in names.items()}
    for reg in Registration.objects.filter(tournament=tournament, user_id__in=names, is_deleted=False).select_related('user'):
        data = reg.registration_data if isinstance(reg.registration_data, dict) else {}
        found[reg.user_id] |= {reg.user.username, str(data.get('ign') or '')}
    for user_id, ign in GameProfile.objects.filter(user_id__in=names, game=tournament.game).values_list('user_id', 'ign'):
        found[user_id].add(ign or '')
    return {pid: [name for name in known if name] for pid, known in found.items()}


def match_names(texts, aliases):
    """{text on the screen: participant id}, the surest match first and each player once. One name and one player left over must be each other."""
    texts = list(dict.fromkeys(text for text in texts if text))
    scored = sorted(((max(name_similarity(text, name) for name in known), text, pid) for text in texts for pid, known in aliases.items()),
                    key=lambda row: -row[0])
    found = {}
    for score, text, pid in scored:
        if score >= CLOSE_ENOUGH and text not in found and pid not in found.values():
            found[text] = pid
    for text in texts:  # the same player read twice, a letter apart
        twin = max(found, key=lambda known: name_similarity(text, known), default=None)
        if text not in found and twin and name_similarity(text, twin) >= 0.8:
            found[text] = found[twin]
    left_texts, left_ids = [t for t in texts if t not in found], [p for p in aliases if p not in found.values()]
    if len(left_texts) == len(left_ids) == 1:
        found[left_texts[0]] = left_ids[0]
    return found


def _number(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 99 else None


def shape(raw, names, aliases):
    """The model's answer as {'pairs': [[id, id]], 'results': [...], 'unknown': [names nobody has]}, with nothing taken on trust."""
    rows = []
    for item in raw.get('matches') if isinstance(raw, dict) and isinstance(raw.get('matches'), list) else []:
        if isinstance(item, dict):
            rows.append({'round': _number(item.get('round')) or 1, 'texts': [str(item.get(key) or '').strip()[:60] for key in ('player1', 'player2')],
                         'score': [_number(item.get(key)) for key in ('score1', 'score2')],
                         'pens': [_number(item.get(key)) for key in ('penalties1', 'penalties2')]})
    found = match_names([text for row in rows for text in row['texts']], aliases)
    pairs, results = [], []
    for row in sorted(rows, key=lambda row: row['round']):
        a, b = (found.get(text) for text in row['texts'])
        if row['round'] == 1:
            pairs.append([a, b])
        if a and b and None not in row['score']:
            level = row['score'][0] == row['score'][1]
            results.append({'a': a, 'b': b, 'names': [names[a], names[b]], 'score': row['score'], 'pens': row['pens'] if level else [None, None]})
    return {'pairs': pairs, 'results': results,
            'unknown': [text for text in dict.fromkeys(text for row in rows for text in row['texts']) if text and text not in found]}


def read(tournament, names, image_bytes, content_type):
    """``names``: {participant id: name} of the players in this in-game tournament. Raises ScreenshotError."""
    aliases = _aliases(tournament, names)
    listed = ', '.join(dict.fromkeys(name for known in aliases.values() for name in known))
    return shape(call_gemini_vision_json(PROMPT.format(names=listed), image_bytes, content_type), names, aliases)
