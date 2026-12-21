"""Leaderboard views for competition app (Phase 9 - Service Layer)."""
import json
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect, render, get_object_or_404
from django.template.response import TemplateResponse
from django.utils.safestring import mark_safe
from apps.competition.models import GameRankingConfig
from apps.competition.services.competition_service import CompetitionService
from apps.common.media.derivatives import variant_url as _variant_url


def _icon_variant(field):
    """Resized logo (small badge) when derivatives are on; the original otherwise."""
    return _variant_url(field, "thumb")
from apps.games.models import Game
from apps.common.seo import breadcrumb_schema, build_seo
from deltacrown.branding import BRAND
from apps.common.media.derivatives import icon_url as _icon  # CDN/derivative icon, else the original URL


def _entries_modal_json(entries):
    """Serialize entries into a {team_url: {...}} map for the detail modal."""
    data = {}
    for e in entries:
        data[e.team_url] = {
            'name': e.team_name,
            'tag': e.team_tag or '',
            'url': e.team_url,
            'logo': e.team_logo_url or '',
            'banner': e.team_banner_url or '',
            'org': e.organization_name or '',
            'org_slug': e.organization_slug or '',
            'independent': bool(e.is_independent),
            'score': e.score,
            'tier': e.tier,
            'activity': e.activity_score,
            'game': e.game_name or '',
            'game_color': getattr(e, 'game_color', '#A9B1C2'),
            'game_short': getattr(e, 'game_short', ''),
            'rank': e.rank,
            'roster': e.roster_avatars or [],
        }
    return mark_safe(json.dumps(data))


def _ranking_itemlist_schema(entries, page_url):
    return {
        '@context': 'https://schema.org',
        '@type': 'ItemList',
        'name': f"{BRAND['name']} {BRAND['features']['ranking_points']} Rankings",
        'url': page_url,
        'itemListElement': [
            {
                '@type': 'ListItem',
                'position': entry.rank,
                'url': entry.team_url,
                'name': entry.team_name,
            }
            for entry in entries[:20]
            if getattr(entry, 'team_url', '')
        ],
    }


# Tier display info for the tier explainer section (Crown Points system)
TIER_DETAILS = [
    {'name': 'The Crown', 'icon': 'fa-crown', 'icon_color': 'text-yellow-300', 'bg_class': 'bg-yellow-400/10', 'threshold': '30,000'},
    {'name': 'Legend', 'icon': 'fa-fire', 'icon_color': 'text-red-400', 'bg_class': 'bg-red-500/10', 'threshold': '8,000'},
    {'name': 'Master', 'icon': 'fa-gem', 'icon_color': 'text-blue-400', 'bg_class': 'bg-blue-500/10', 'threshold': '2,000'},
    {'name': 'Elite', 'icon': 'fa-medal', 'icon_color': 'text-cyan-400', 'bg_class': 'bg-cyan-500/10', 'threshold': '500'},
    {'name': 'Challenger', 'icon': 'fa-shield-alt', 'icon_color': 'text-orange-400', 'bg_class': 'bg-orange-500/10', 'threshold': '100'},
    {'name': 'Rookie', 'icon': 'fa-seedling', 'icon_color': 'text-slate-400', 'bg_class': 'bg-slate-500/10', 'threshold': '0'},
]


def _next_tier(score):
    """Points still needed for the next tier above ``score``, or None at the top. Reads the thresholds in TIER_DETAILS."""
    steps = sorted(((int(t['threshold'].replace(',', '')), t['name']) for t in TIER_DETAILS), reverse=True)
    higher = [(need, name) for need, name in steps if need > (score or 0)]
    if not higher:
        return None
    need, name = higher[-1]
    return {'name': name, 'points': need - (score or 0)}


def _get_game_configs_with_colors(user=None):
    """Get all active GameRankingConfigs enriched with game color and icon info.

    Smart sorting:
    - Logged-in users with teams: their games first (primary team first)
    - Guests / users without teams: trending order (VAL, EFB, PUBG, FF, ...)
    Only returns configs whose game_id also appears in active Game entries OR
    the config itself is active (fallback for ranking-only games).
    """
    configs = list(GameRankingConfig.objects.filter(is_active=True).order_by('game_name'))

    # Build lookup from Game model (multiple keys per game for fuzzy matching)
    game_meta = {}
    try:
        for game in Game.objects.filter(is_active=True):
            icon_url = _icon(game.icon) if game.icon else None
            logo_url = _icon(game.logo) if game.logo else None
            meta = {
                'game_pk': game.id,
                'color': game.primary_color or '#64748b',
                'icon_url': icon_url or logo_url,   # fallback icon→logo
                'logo_url': logo_url,
                'display_name': game.display_name or game.name,
            }
            # Index by every plausible key
            for key in filter(None, [
                game.short_code.upper() if game.short_code else None,
                game.slug.upper() if game.slug else None,
                game.name.upper() if game.name else None,
            ]):
                game_meta[key] = meta
    except Exception:
        pass

    for config in configs:
        cid = config.game_id.upper()
        meta = game_meta.get(cid)
        # Secondary: try game_name as lookup key
        if not meta:
            meta = game_meta.get(config.game_name.upper())
        # Tertiary: prefix match (e.g. "PUBG" matches "PUBG MOBILE", "COD" matches "CODM")
        if not meta:
            for key, m in game_meta.items():
                if key.startswith(cid) or cid.startswith(key):
                    meta = m
                    break
        config.color = meta.get('color', '#64748b') if meta else '#64748b'
        config.icon_url = meta.get('icon_url') if meta else None
        config.logo_url = meta.get('logo_url') if meta else None
        config.display_name = meta.get('display_name', config.game_name) if meta else config.game_name
        config.game_pk = meta.get('game_pk') if meta else None

    # ── Smart sorting ──
    # Determine user's game priorities
    user_game_ids = []
    if user and user.is_authenticated:
        try:
            highlights = CompetitionService.get_user_team_highlights(user.id)
            if highlights and highlights.get('teams'):
                seen = set()
                for t in highlights['teams']:
                    # team dicts may have game_id
                    gid = t.get('game_pk')
                    if gid and gid not in seen:
                        user_game_ids.append(gid)
                        seen.add(gid)
        except Exception:
            pass

    # Trending order fallback
    TRENDING_ORDER = ['VAL', 'EFB', 'PUBG', 'FF', 'CS2', 'DOTA2', 'LOL',
                      'APEX', 'COD', 'FORT', 'OW2', 'R6', 'RL']

    def sort_key(cfg):
        cid = cfg.game_id
        if cfg.game_pk in user_game_ids:
            return (0, user_game_ids.index(cfg.game_pk))
        if cid in TRENDING_ORDER:
            return (1, TRENDING_ORDER.index(cid))
        return (2, cfg.game_name)

    configs.sort(key=sort_key)
    for cfg in configs:
        cfg.is_mine = cfg.game_pk in user_game_ids
    return configs


PAGE_SIZE = 50


def _entries_to_json(entries):
    """Serialize RankingEntry list to JSON-safe dicts for AJAX load-more."""
    return [
        {
            'rank': e.rank,
            'team_name': e.team_name,
            'team_slug': e.team_slug,
            'team_url': e.team_url,
            'team_tag': e.team_tag or '',
            'team_logo_url': e.team_logo_url or '',
            'team_banner_url': e.team_banner_url or '',
            'organization_name': e.organization_name or '',
            'organization_slug': e.organization_slug or '',
            'is_independent': e.is_independent,
            'score': e.score,
            'tier': e.tier,
            'activity_score': e.activity_score,
            'game_name': e.game_name or '',
            'roster_avatars': e.roster_avatars or [],
        }
        for e in entries
    ]


def leaderboard_global(request):
    """
    Global leaderboard showing all teams ranked by global_score.

    Phase 9: Uses CompetitionService for data retrieval.
    Phase 11: Redesigned with game selector tabs and premium theme.

    Query params:
    - tier: Filter by tier (THE_CROWN, LEGEND, MASTER, ELITE, CHALLENGER, ROOKIE)
    - verified_only: Show only teams with STABLE/ESTABLISHED confidence (1/0)
    """
    # Check if competition app is enabled
    if not getattr(settings, 'COMPETITION_APP_ENABLED', False):
        # Return a TemplateResponse so tests can inspect `response.template_name`.
        return TemplateResponse(request, ['competition/leaderboards/unavailable.html'], {
            'message': 'Rankings are temporarily unavailable. Please check back later.'
        })

    # Get filter params
    tier_filter = request.GET.get('tier', '').upper()
    verified_only = request.GET.get('verified_only') == '1'
    sort_filter = bool(request.GET.get('sort'))
    page = max(1, int(request.GET.get('page', '1') or '1'))
    offset = (page - 1) * PAGE_SIZE

    # A signed-in player lands on the ranking of their own game; "All games" (?all=1) opts out.
    game_configs = _get_game_configs_with_colors(user=request.user)
    if request.user.is_authenticated and not request.GET.get('all') and request.method == 'GET':
        mine = next((cfg for cfg in game_configs if cfg.is_mine), None)
        if mine:
            return redirect('competition:leaderboard_game', game_id=mine.game_id)

    # Use service layer
    response = CompetitionService.get_global_rankings(
        tier=tier_filter if tier_filter else None,
        verified_only=verified_only,
        limit=PAGE_SIZE,
        offset=offset,
    )

    # Get user's team highlights if authenticated
    user_highlights = None
    user_teams_display = []
    if request.user.is_authenticated:
        user_highlights = CompetitionService.get_user_team_highlights(request.user.id)
        # Enrich with logo URLs for the My Teams panel
        if user_highlights and user_highlights.get('teams'):
            try:
                from apps.organizations.models import Team as OrgTeam
                _ids = [t['team_id'] for t in user_highlights['teams']]
                _logos = {t.id: _icon_variant(t.logo) if t.logo else None
                          for t in OrgTeam.objects.filter(id__in=_ids).only('id', 'logo')}
                for _t in user_highlights['teams']:
                    _t['logo_url'] = _logos.get(_t['team_id'])
                user_teams_display = user_highlights['teams']
            except Exception:
                pass

    # Compute max score for score bar width
    max_score = max((e.score for e in response.entries), default=1) or 1

    # Seasons for the season selector
    seasons = []
    active_season = None
    try:
        from apps.leaderboards.models import Season
        for _s in Season.objects.all().order_by('-start_date'):
            sd = {
                'id': _s.season_id,
                'name': _s.name,
                'start': _s.start_date,
                'end': _s.end_date,
                'active': _s.is_active,
            }
            seasons.append(sd)
            if _s.is_active:
                active_season = sd
    except Exception:
        pass

    # Build sidebar games list from the Game model (only truly active games).
    sidebar_games = []
    try:
        for _g in Game.objects.filter(is_active=True).order_by('name'):
            sidebar_games.append({
                'id': _g.id,
                'short_code': _g.short_code or '',
                'display_name': _g.display_name or _g.name,
                'slug': _g.slug or '',
                'color': _g.primary_color or '#64748b',
                'icon_url': _icon(_g.icon) if _g.icon else (_icon(_g.logo) if _g.logo else None),
            })
    except Exception:
        pass

    # Enrich each entry with its game's accent color + short code.
    from collections import Counter as _Counter
    _game_meta = {}
    for _sg in sidebar_games:
        _dn = _sg['display_name']
        _game_meta[_dn] = (_sg['color'], _sg['short_code'])
    for _cfg in game_configs:
        _game_meta.setdefault(_cfg.game_name, (_cfg.color, _cfg.game_id))
        _dn = getattr(_cfg, 'display_name', None)
        if _dn:
            _game_meta.setdefault(_dn, (_cfg.color, _cfg.game_id))
    _counts = _Counter((getattr(e, 'game_name', '') or '') for e in response.entries)
    for _e in response.entries:
        _gn = getattr(_e, 'game_name', '') or ''
        _meta = _game_meta.get(_gn)
        _e.game_color = _meta[0] if _meta else '#A9B1C2'
        _e.game_short = _meta[1] if _meta else (_gn[:4].upper() if _gn else '')

    # Mark entries that belong to the logged-in user's teams
    _user_slugs = set()
    if user_teams_display:
        _user_slugs = {t.get('team_slug', '') for t in user_teams_display}
    for _e in response.entries:
        _e.is_user_team = (_e.team_slug in _user_slugs) if _user_slugs else False
    my_entry = next((e for e in response.entries if e.is_user_team), None)

    # Build per-game sections for the global view (top 5 per game)
    game_sections = []
    entries_by_game = {}
    for entry in response.entries:
        gn = getattr(entry, 'game_name', '') or ''
        if gn:
            entries_by_game.setdefault(gn, []).append(entry)
    for cfg in game_configs:
        game_entries = entries_by_game.get(cfg.game_name, [])
        if not game_entries:
            game_entries = entries_by_game.get(getattr(cfg, 'display_name', ''), [])
        if game_entries:
            sec_max = max((e.score for e in game_entries), default=1) or 1
            game_sections.append({
                'game_id': cfg.game_id,
                'display_name': getattr(cfg, 'display_name', cfg.game_name),
                'game_name': cfg.game_name,
                'color': cfg.color,
                'icon_url': getattr(cfg, 'icon_url', None),
                'entries': game_entries[:5],
                'total_count': len(game_entries),
                'max_score': sec_max,
            })

    # AJAX load-more: return JSON
    if request.GET.get('format') == 'json' and request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'entries': _entries_to_json(response.entries),
            'has_next_page': (offset + PAGE_SIZE) < response.total_count,
            'total_count': response.total_count,
            'page': page,
        })

    context = {
        'rankings': response,
        'entries': response.entries,
        'sidebar_games': sidebar_games,
        'seasons': seasons,
        'active_season': active_season,
        'total_count': response.total_count,
        'tier_filter': tier_filter,
        'verified_only': verified_only,
        'available_tiers': ['THE_CROWN', 'LEGEND', 'MASTER', 'ELITE', 'CHALLENGER', 'ROOKIE'],
        'is_global': True,
        'user_highlights': user_highlights,
        'user_teams_display': user_teams_display,
        'query_count': response.query_count,
        'game_configs': game_configs,
        'game_sections': game_sections,
        'entries_json': _entries_modal_json(response.entries),
        'max_score': max_score,
        'selected_game': None,
        'selected_game_name': None,
        'my_entry': my_entry,
        'my_next': _next_tier(my_entry.score) if my_entry else None,
        'tier_details': TIER_DETAILS,
        'current_page': page,
        'has_next_page': (offset + PAGE_SIZE) < response.total_count,
        'has_prev_page': page > 1,
        'page_size': PAGE_SIZE,
        'seo': build_seo(
            title=f"{BRAND['features']['ranking_points']} Rankings | {BRAND['name']}",
            description=f"Browse {BRAND['name']} {BRAND['features']['ranking_points']} rankings, tiers, teams, and competitive leaderboard movement across Bangladesh, South Asia, and the wider platform.",
            path='/competition/leaderboards/',
            noindex=bool(tier_filter or verified_only or sort_filter or page > 1 or response.total_count == 0),
            schema=[
                breadcrumb_schema([('Home', '/'), ('Rankings', '/competition/leaderboards/')]),
                _ranking_itemlist_schema(response.entries, '/competition/leaderboards/'),
            ],
        ),
    }

    response = render(request, 'competition/leaderboards/leaderboard_global.html', context)
    response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    try:
        response.template_name = [ 'competition/leaderboards/leaderboard_global.html' ]
    except Exception:
        pass
    return response


def leaderboard_game(request, game_id):
    """
    Per-game leaderboard showing teams ranked by game-specific score.

    Phase 9: Uses CompetitionService for data retrieval.
    Phase 11: Redesigned with game selector tabs and premium theme.

    Query params:
    - tier: Filter by tier
    - verified_only: Show only teams with STABLE/ESTABLISHED confidence
    - season_id: (Optional) Filter by season (not yet implemented)
    """
    # Check if competition app is enabled
    if not getattr(settings, 'COMPETITION_APP_ENABLED', False):
        return TemplateResponse(request, ['competition/leaderboards/unavailable.html'], {
            'message': 'Rankings are temporarily unavailable. Please check back later.'
        })

    # Get game config
    game_config = get_object_or_404(GameRankingConfig, game_id=game_id)

    # Get filter params
    tier_filter = request.GET.get('tier', '').upper()
    verified_only = request.GET.get('verified_only') == '1'
    sort_filter = bool(request.GET.get('sort'))
    page = max(1, int(request.GET.get('page', '1') or '1'))
    offset = (page - 1) * PAGE_SIZE

    # Use service layer
    response = CompetitionService.get_game_rankings(
        game_id=game_id,
        tier=tier_filter if tier_filter else None,
        verified_only=verified_only,
        limit=PAGE_SIZE,
        offset=offset,
    )

    # Get user's team highlights if authenticated
    user_highlights = None
    user_teams_display = []
    if request.user.is_authenticated:
        user_highlights = CompetitionService.get_user_team_highlights(request.user.id)
        if user_highlights and user_highlights.get('teams'):
            try:
                from apps.organizations.models import Team as OrgTeam
                _ids = [t['team_id'] for t in user_highlights['teams']]
                _logos = {t.id: _icon_variant(t.logo) if t.logo else None
                          for t in OrgTeam.objects.filter(id__in=_ids).only('id', 'logo')}
                for _t in user_highlights['teams']:
                    _t['logo_url'] = _logos.get(_t['team_id'])
                user_teams_display = user_highlights['teams']
            except Exception:
                pass

    # Compute max score for score bar width
    max_score = max((e.score for e in response.entries), default=1) or 1

    # Game configs for the game selector tabs
    game_configs = _get_game_configs_with_colors(user=request.user)

    # Build sidebar games from Game model (same as global view)
    sidebar_games = []
    try:
        for _g in Game.objects.filter(is_active=True).order_by('name'):
            sidebar_games.append({
                'id': _g.id,
                'short_code': _g.short_code or '',
                'display_name': _g.display_name or _g.name,
                'slug': _g.slug or '',
                'color': _g.primary_color or '#64748b',
                'icon_url': _icon(_g.icon) if _g.icon else (_icon(_g.logo) if _g.logo else None),
            })
    except Exception:
        pass

    # Enrich each entry with its game's accent color + short code
    from collections import Counter as _Counter
    _game_meta = {}
    for _sg in sidebar_games:
        _game_meta[_sg['display_name']] = (_sg['color'], _sg['short_code'])
    for _cfg in game_configs:
        _game_meta.setdefault(_cfg.game_name, (_cfg.color, _cfg.game_id))
        _dn = getattr(_cfg, 'display_name', None)
        if _dn:
            _game_meta.setdefault(_dn, (_cfg.color, _cfg.game_id))
    _counts = _Counter((getattr(e, 'game_name', '') or '') for e in response.entries)
    for _e in response.entries:
        _gn = getattr(_e, 'game_name', '') or ''
        _meta = _game_meta.get(_gn)
        _e.game_color = _meta[0] if _meta else '#A9B1C2'
        _e.game_short = _meta[1] if _meta else (_gn[:4].upper() if _gn else '')
    for _cfg in game_configs:
        _cfg.team_count = _counts.get(_cfg.game_name, 0)
    _user_slugs = {t.get('team_slug', '') for t in user_teams_display}
    for _e in response.entries:
        _e.is_user_team = _e.team_slug in _user_slugs
        _e.game_name = game_config.game_name
    my_entry = next((e for e in response.entries if e.is_user_team), None)

    # AJAX load-more: return JSON
    if request.GET.get('format') == 'json' and request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'entries': _entries_to_json(response.entries),
            'has_next_page': (offset + PAGE_SIZE) < response.total_count,
            'total_count': response.total_count,
            'page': page,
        })

    context = {
        'rankings': response,
        'entries': response.entries,
        'sidebar_games': sidebar_games,
        'total_count': response.total_count,
        'entries_json': _entries_modal_json(response.entries),
        'game_config': game_config,
        'game_id': game_id,
        'tier_filter': tier_filter,
        'verified_only': verified_only,
        'available_tiers': ['THE_CROWN', 'LEGEND', 'MASTER', 'ELITE', 'CHALLENGER', 'ROOKIE'],
        'is_global': False,
        'user_highlights': user_highlights,
        'user_teams_display': user_teams_display,
        'query_count': response.query_count,
        'game_configs': game_configs,
        'max_score': max_score,
        'selected_game': game_id,
        'selected_game_name': game_config.game_name,
        'my_entry': my_entry,
        'my_next': _next_tier(my_entry.score) if my_entry else None,
        'tier_details': TIER_DETAILS,
        'current_page': page,
        'has_next_page': (offset + PAGE_SIZE) < response.total_count,
        'has_prev_page': page > 1,
        'page_size': PAGE_SIZE,
        'seo': build_seo(
            title=f"{game_config.game_name} {BRAND['features']['ranking_points']} Rankings | {BRAND['name']}",
            description=f"Browse {game_config.game_name} {BRAND['features']['ranking_points']} rankings, tiers, teams, and competitive leaderboard movement across Bangladesh, South Asia, and {BRAND['name']}.",
            path=f'/competition/leaderboards/{game_id}/',
            noindex=bool(tier_filter or verified_only or sort_filter or page > 1 or response.total_count == 0),
            schema=[
                breadcrumb_schema([
                    ('Home', '/'),
                    ('Rankings', '/competition/leaderboards/'),
                    (game_config.game_name, f'/competition/leaderboards/{game_id}/'),
                ]),
                _ranking_itemlist_schema(response.entries, f'/competition/leaderboards/{game_id}/'),
            ],
        ),
    }

    response = render(request, 'competition/leaderboards/leaderboard_global.html', context)
    response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    try:
        response.template_name = [ 'competition/leaderboards/leaderboard_global.html' ]
    except Exception:
        pass
    return response
