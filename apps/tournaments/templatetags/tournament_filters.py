"""Custom template filters for tournaments."""

from django import template
from django.contrib.humanize.templatetags.humanize import intcomma
from django.templatetags.static import static
from deltacrown.branding import BRAND
from apps.common.game_poster_preview import static_poster
from apps.tournaments.services.duo_service import is_duo
from apps.tournaments.services.public_presentation import public_description
from apps.tournaments.services.prize_config_service import PrizeConfigService
from apps.tournaments.services.rich_text import render_rich_text

register = template.Library()
register.filter('public_event_description', public_description)


@register.filter
def tournament_fallback_art(tournament):
    return static_poster(getattr(tournament.game, 'slug', '')) or static(BRAND['social_image'])


@register.filter
def tournament_entry_type(tournament):
    if is_duo(tournament):
        return 'Duo'
    return 'Solo' if tournament.participation_type == tournament.SOLO else 'Team'


@register.filter
def reward_amount(amount, currency):
    """Present a configured monetary or coin amount using public brand vocabulary."""
    value = intcomma(int(amount) if amount == int(amount) else amount)
    currency = str(currency or '').upper()
    if currency == 'DC':
        return f"{value} {BRAND['features']['coins']}"
    if currency == 'BDT':
        return f'৳{value}'
    return f'{currency} {value}'.strip()


@register.filter
def tournament_rewards(tournament):
    # Accepts a Tournament or the plain dict the "recent winners" rail passes.
    get = tournament.get if isinstance(tournament, dict) else lambda key, default=None: getattr(tournament, key, default)
    rewards = []
    if get('prize_pool'):
        rewards.append(reward_amount(get('prize_pool'), get('prize_currency')))
    if get('prize_deltacoin'):
        rewards.append(reward_amount(get('prize_deltacoin'), 'DC'))
    return ' + '.join(rewards)


@register.filter
def configured_placement_rewards(tournament):
    pool = PrizeConfigService.placement_pool(tournament)
    amounts = []
    if pool['fiat']:
        amounts.append(reward_amount(pool['fiat'], pool['currency']))
    if pool['coins']:
        amounts.append(f"{intcomma(pool['coins'])} {BRAND['name']} {BRAND['features']['coins']}")
    return ' + '.join(amounts)


@register.filter
def tournament_entry_fee(tournament):
    if not tournament.has_entry_fee:
        return 'Free'
    if tournament.entry_fee_currency == 'DC' and tournament.entry_fee_deltacoin:
        return reward_amount(tournament.entry_fee_deltacoin, 'DC')
    return reward_amount(tournament.entry_fee_amount, tournament.entry_fee_currency)

# Existing template filter names share the same safe renderer.
register.filter('sanitize_html', render_rich_text)
register.filter('render_rulebook', render_rich_text)
render_rulebook = render_rich_text


@register.filter
def subtract(value, arg):
    """Subtract arg from value."""
    try:
        return int(value) - int(arg)
    except (ValueError, TypeError):
        return 0


@register.simple_tag
def remaining_slots(max_participants, current_count):
    """Calculate remaining slots."""
    try:
        remaining = int(max_participants) - int(current_count)
        return max(0, remaining)
    except (ValueError, TypeError):
        return 0


_GLYPH_KEYWORDS = (
    ('fps', ('valorant', 'cs2', 'csgo', 'counter', 'r6', 'rainbow', 'codm', 'call-of-duty', 'cod')),
    ('moba', ('dota', 'lol', 'league', 'mlbb', 'mobile-legends', 'wild-rift', 'honor')),
    ('br', ('pubg', 'freefire', 'free-fire', 'apex', 'fortnite', 'warzone')),
    ('sport', ('football', 'fc', 'fifa', 'pes', 'soccer')),
    ('hero', ('ow2', 'overwatch')),
    ('rocket', ('rocket',)),
)
_GLYPH_BY_CATEGORY = {'FPS': 'fps', 'MOBA': 'moba', 'BR': 'br', 'SPORTS': 'sport'}


@register.filter
def game_glyph(game):
    """Symbol id of the genre mark shown when a game has no uploaded icon (a Game, a dict with a slug, or a slug)."""
    if isinstance(game, dict):
        slug, category = game.get('slug'), game.get('category')
    else:
        slug, category = getattr(game, 'slug', game), getattr(game, 'category', '')
    slug = str(slug or '').lower()
    for glyph, words in _GLYPH_KEYWORDS:
        if any(w in slug for w in words):
            return f'gl-{glyph}'
    return f"gl-{_GLYPH_BY_CATEGORY.get(str(category or '').upper(), 'pad')}"


@register.filter
def initials(value, length=2):
    """Meaningful initials for an avatar tile: "Striker FC" -> "SF", "uat_player1" -> "UP", "eFootball" -> "EF"."""
    import re
    text = str(value or '').strip()
    if not text:
        return '?'
    length = int(length or 2)
    words = [w for w in re.split(r"[\s_\-.]+", text) if w]
    letters = [w[0] for w in words if w[0].isalnum() and w.lower() not in ('of', 'the', 'and', 'a', 'vs')]
    if len(letters) >= 2:
        return ''.join(letters[:length]).upper()
    return re.sub(r'[^0-9A-Za-z]', '', text)[:length].upper() or text[:length].upper()


def _dx_av(name, image, size, extra):
    """Avatar for the tournament page: the real image when there is one, else initials on a stable hue."""
    import re
    import zlib
    from django.utils.html import format_html
    text = str(name or '').strip()
    if not text or text.upper() == 'TBD':
        return format_html('<span class="dx-av dx-av--tbd {}" style="--s:{}px" aria-hidden="true"><i data-lucide="hourglass"></i></span>', extra, size)
    if image:
        return format_html('<span class="dx-av {}" style="--s:{}px" aria-hidden="true"><img src="{}" alt="" loading="lazy" decoding="async"></span>', extra, size, image)
    words = [w for w in re.split(r"[\s_\-.]+", text) if w]
    if not text[0].isascii():
        initials = text[0]
    elif len(words) > 1:
        initials = (words[0][0] + words[1][0]).upper()
    else:
        initials = text[:2].upper()
    hue = zlib.crc32(text.encode('utf-8')) % 360
    return format_html('<span class="dx-av {}" style="--s:{}px;--h:{}" aria-hidden="true">{}</span>', extra, size, hue, initials)


@register.simple_tag
def dx_av(name, image='', size=32, extra='', tip=False):
    """An avatar; with tip=1 hovering or focusing it shows the full name."""
    from django.utils.html import format_html
    html = _dx_av(name, image, size, extra)
    if tip and str(name or '').strip():
        return format_html('<span class="dx-tip" data-tip="{}" tabindex="0">{}</span>', str(name).strip(), html)
    return html
