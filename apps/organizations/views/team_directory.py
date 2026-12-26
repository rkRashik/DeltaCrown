"""Find a team (/teams/find/): teams looking for players, and players looking for a team."""

from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q
from django.shortcuts import render
from django.urls import reverse

from apps.common.public_cache import public_cache_get_or_set
from apps.common.seo import breadcrumb_schema, build_seo
from apps.games.models import Game, GameRole
from apps.organizations.choices import MembershipRole, MembershipStatus, TeamStatus
from apps.organizations.models.recruitment import RecruitmentPosition
from apps.organizations.models.team import Team
from apps.organizations.services.recruitment_discovery import (
    active_recruitment_positions_prefetch,
    build_recruitment_summary,
    get_available_player_summaries,
)
from deltacrown.branding import brand_copy

PAGE_SIZE = 24
MAX_RESULTS = 240  # shortcut: match scores are worked out in Python, move them to SQL if a filter ever returns more


def _team_manage_url(team):
    if team.organization:
        url = reverse(
            "organizations:org_team_manage",
            kwargs={"org_slug": team.organization.slug, "team_slug": team.slug},
        )
    else:
        url = reverse("organizations:team_manage", kwargs={"team_slug": team.slug})
    return f"{url}#recruiting"


def _manageable_teams(user):
    if not user.is_authenticated:
        return []
    return list(
        Team.objects.filter(status=TeamStatus.ACTIVE)
        .filter(
            Q(created_by=user) | Q(organization__ceo=user) | Q(pk__in=user.team_memberships.filter(
                status=MembershipStatus.ACTIVE, role__in=[MembershipRole.OWNER, MembershipRole.MANAGER],
            ).values('team_id'))
        )
        .select_related('organization')
        .order_by('name')[:50]
    )


def _preferred_game_for_user(user):
    if not user.is_authenticated:
        return None

    try:
        from apps.user_profile.models import GameProfile, UserProfile
    except Exception:
        return None

    profile = (
        UserProfile.objects.filter(user=user)
        .select_related("primary_team", "primary_game")
        .first()
    )
    if profile:
        if profile.primary_team and profile.primary_team.game_id:
            game = Game.objects.filter(id=profile.primary_team.game_id, is_active=True).first()
            if game:
                return game
        if profile.primary_game and profile.primary_game.is_active:
            return profile.primary_game

    passport = (
        GameProfile.objects.filter(
            user=user,
            status=GameProfile.STATUS_ACTIVE,
            visibility=GameProfile.VISIBILITY_PUBLIC,
            game__is_active=True,
        )
        .select_related("game")
        .order_by("-is_lft", "-is_pinned", "pinned_order", "sort_order", "game__display_name")
        .first()
    )
    return passport.game if passport else None


def _public_passport_options(user):
    if not user.is_authenticated:
        return []

    try:
        from apps.user_profile.models import GameProfile
    except Exception:
        return []

    passports = (
        GameProfile.objects.filter(
            user=user,
            status=GameProfile.STATUS_ACTIVE,
            visibility=GameProfile.VISIBILITY_PUBLIC,
            game__is_active=True,
        )
        .select_related("game")
        .order_by("-is_lft", "-is_pinned", "pinned_order", "sort_order", "game__display_name")[:12]
    )
    return [
        {
            "id": passport.id,
            "game_slug": passport.game.slug,
            "game_label": passport.game.display_name,
            "label": f"{passport.game.display_name} - {passport.in_game_name or passport.ign or 'Public passport'}",
            "is_lft": bool(passport.is_lft),
        }
        for passport in passports
    ]


def _game_ranks(game):
    ranks = []
    for item in (getattr(game, "available_ranks", None) or []):
        if isinstance(item, dict):
            label = item.get("label") or item.get("value")
            if label:
                ranks.append(str(label))
        elif item:
            ranks.append(str(item))
    return ranks


def _norm(value):
    return str(value or "").strip().lower()


def _role_hit(need, role_set):
    n = _norm(need)
    if not n or not role_set:
        return False
    return any(r and (r in n or n in r) for r in role_set)


def _viewer_player_ctx(user, preferred_game):
    """What the signed-in user looks like as a candidate (for scoring teams)."""
    if not user.is_authenticated:
        return None
    try:
        from apps.user_profile.models import CareerProfile, GameProfile
    except Exception:
        return None

    career = (
        CareerProfile.objects.filter(user_profile__user=user)
        .only("primary_roles", "secondary_roles", "preferred_region")
        .first()
    )
    roles = set()
    region = ""
    if career:
        for grp in (career.primary_roles, career.secondary_roles):
            if isinstance(grp, list):
                roles.update(_norm(r) for r in grp if r)
        region = _norm(career.preferred_region)

    game_slug = preferred_game.slug if preferred_game else ""
    rank_name, platform = "", ""
    passport_qs = GameProfile.objects.filter(
        user=user,
        status=GameProfile.STATUS_ACTIVE,
        visibility=GameProfile.VISIBILITY_PUBLIC,
        game__is_active=True,
    ).select_related("game")
    passport = None
    if game_slug:
        passport = passport_qs.filter(game__slug=game_slug).first()
    passport = passport or passport_qs.order_by("-is_lft", "-is_pinned").first()
    if passport:
        if not game_slug:
            game_slug = passport.game.slug
        rank_name = passport.rank_name or ""
        platform = _norm(passport.platform)
        if not region:
            region = _norm(passport.region)
        if passport.main_role:
            roles.add(_norm(passport.main_role))

    if not (game_slug or roles or region):
        return None
    return {"game": game_slug, "roles": roles, "region": region, "platform": platform, "rank": rank_name}


def _viewer_manager_ctx(teams, games):
    """What the viewer's own teams need (for scoring players)."""
    if not teams:
        return None
    slugs = {g.id: g.slug for g in games}
    games = {slugs[t.game_id] for t in teams if t.game_id in slugs}
    regions = {_norm(t.region) for t in teams if t.region}
    platforms = {_norm(t.platform) for t in teams if t.platform}
    roles = set()
    positions = (
        RecruitmentPosition.objects.filter(team_id__in=[t.id for t in teams], is_active=True)
        .only("role_category", "title", "region", "platform")
    )
    for pos in positions:
        if pos.role_category:
            roles.add(_norm(pos.get_role_category_display()))
        if pos.title:
            roles.add(_norm(pos.title))
        if pos.region:
            regions.add(_norm(pos.region))
        if pos.platform:
            platforms.add(_norm(pos.platform))
    if not (games or roles or regions or platforms):
        return None
    return {"games": games, "roles": roles, "regions": regions, "platforms": platforms}


def _score_components(components):
    """components: list of (label, weight, applicable, met, value).
    Returns (score 0-100 or None, breakdown list)."""
    applicable = [c for c in components if c[2]]
    breakdown = [{"label": c[0], "met": bool(c[3]), "value": c[4]} for c in applicable]
    total = sum(c[1] for c in applicable)
    if len(applicable) < 2:  # the same game alone says nothing about fit
        return None, []
    got = sum(c[1] for c in applicable if c[3])
    return round(100 * got / total), breakdown


def _match_team(team, game_obj, summary, pctx):
    if not pctx:
        return None, []
    g = getattr(game_obj, "slug", "")
    need = summary.get("title") or summary.get("role_category") or ""
    region = summary.get("region") or team.region or ""
    platform = summary.get("platform") or team.platform or ""
    return _score_components([
        ("Same game", 45, bool(pctx["game"]), bool(g) and g == pctx["game"], getattr(game_obj, "display_name", "")),
        ("Needs your role", 25, bool(pctx["roles"]), _role_hit(need, pctx["roles"]), need or "—"),
        ("Region compatible", 15, bool(pctx["region"]), bool(region) and _norm(region) == pctx["region"], region or "—"),
        ("Platform compatible", 15, bool(pctx["platform"]), bool(platform) and _norm(platform) == pctx["platform"], platform or "—"),
    ])


def _match_player(player, mctx):
    if not mctx:
        return None, []
    pp = player.get("primary_passport") or {}
    game = pp.get("game_slug") or ""
    roles = {_norm(r) for r in (player.get("roles") or []) if r}
    if pp.get("main_role"):
        roles.add(_norm(pp.get("main_role")))
    region = player.get("region") or pp.get("region") or ""
    platform = pp.get("platform") or ""
    role_met = any(_role_hit(r, mctx["roles"]) for r in roles) if (roles and mctx["roles"]) else False
    return _score_components([
        ("Fits your game", 45, bool(mctx["games"]), bool(game) and game in mctx["games"], pp.get("game") or "—"),
        ("Fills a roster need", 25, bool(mctx["roles"]), role_met, (player.get("roles") or ["—"])[0]),
        ("Region compatible", 15, bool(mctx["regions"]), bool(region) and _norm(region) in mctx["regions"], region or "—"),
        ("Platform compatible", 15, bool(mctx["platforms"]), bool(platform) and _norm(platform) in mctx["platforms"], platform or "—"),
    ])


def _matching_teams(*, game, role, rank, region, platform, q):
    """Public teams that are recruiting. An open position can carry its own region and platform."""
    spots = RecruitmentPosition.objects.filter(is_active=True)
    teams = (
        Team.objects.filter(status=TeamStatus.ACTIVE, visibility='PUBLIC', is_recruiting=True)
        .select_related('organization')
        .prefetch_related(active_recruitment_positions_prefetch())
        .annotate(member_count=Count(
            'vnext_memberships', filter=Q(vnext_memberships__status=MembershipStatus.ACTIVE), distinct=True),
            has_spot=Exists(spots.filter(team_id=OuterRef('pk'))))
    )
    if game:
        teams = teams.filter(game_id=game.id)
    if role:
        teams = teams.filter(pk__in=spots.filter(
            Q(title__icontains=role) | Q(role_category__iexact=role)).values('team_id'))
    if rank:
        teams = teams.filter(pk__in=spots.filter(rank_requirement__icontains=rank).values('team_id'))
    for field, value in (('region', region), ('platform', platform)):
        if value:
            teams = teams.filter(Q(**{f'{field}__icontains': value}) | Q(
                pk__in=spots.filter(**{f'{field}__icontains': value}).values('team_id')))
    if q:
        teams = teams.filter(Q(name__icontains=q) | Q(tag__icontains=q) | Q(
            pk__in=spots.filter(title__icontains=q).values('team_id')))
    return teams


def _facets():
    teams = Team.objects.filter(status=TeamStatus.ACTIVE, visibility='PUBLIC', is_recruiting=True)
    return {field: sorted({v for v in teams.values_list(field, flat=True).distinct() if v})
            for field in ('region', 'platform')}


def find_team(request):
    """
    Query: mode=players, game (slug or "all"), role, rank, region, platform, q, sort, page.
    Without a game the viewer's own game is chosen.
    """
    from apps.user_profile.models import CareerProfile

    get = {key: value.strip()[:60] for key, value in request.GET.items()}
    user = request.user
    mode = 'players' if get.get('mode') == 'players' else 'teams'
    games = list(Game.objects.filter(is_active=True).order_by('display_name'))
    preferred = _preferred_game_for_user(user)
    game = next((g for g in games if g.slug == get['game']), None) if get.get('game') else preferred
    filters = {key: get.get(key, '') for key in ('role', 'rank', 'region', 'platform', 'q')}
    my_teams = _manageable_teams(user)

    viewer = _viewer_player_ctx(user, preferred or game) if mode == 'teams' else _viewer_manager_ctx(my_teams, games)
    sorts = [('match', 'Best match')] if viewer else []
    sorts += [('newest', 'Newest'), ('name', 'Name')] + ([('members', 'Most players')] if mode == 'teams' else [])
    sort = get.get('sort') if get.get('sort') in dict(sorts) else sorts[0][0]

    if mode == 'teams':
        order = {'name': ['name'], 'members': ['-member_count', 'name']}.get(sort, ['-has_spot', '-created_at'])  # recruiting is on by default, so real open spots go first
        by_id = {g.id: g for g in games}
        rows = []
        for team in _matching_teams(game=game, **filters).order_by(*order)[:MAX_RESULTS]:
            row = {'team': team, 'game': by_id.get(team.game_id), 'need': build_recruitment_summary(team)}
            row['match'], row['why'] = _match_team(team, row['game'], row['need'], viewer)
            rows.append(row)
    else:
        rows = get_available_player_summaries(
            limit=MAX_RESULTS, game_slug=game.slug if game else '', region=filters['region'],
            platform=filters['platform'], search_query=filters['q'], role=filters['role'], rank=filters['rank'],
            sort_by=sort)
        for row in rows:
            row['match'], row['why'] = _match_player(row, viewer)
    if sort == 'match':
        rows.sort(key=lambda row: -(row['match'] or 0))  # stable, so ties keep the order above

    facets = public_cache_get_or_set('orgs:find_team:facets', _facets, 300)
    career = CareerProfile.objects.filter(user_profile__user=user).first() if user.is_authenticated else None
    context = {
        'mode': mode, 'page': Paginator(rows, PAGE_SIZE).get_page(get.get('page')), 'games': games, 'game': game,
        'filters': filters, 'has_filters': any(filters.values()), 'sort': sort, 'sorts': sorts, 'facets': facets,
        'roles': list(dict.fromkeys(GameRole.objects.filter(game=game, is_active=True).order_by('order', 'role_name')
                                    .values_list('role_name', flat=True))) if game else [],
        'ranks': _game_ranks(game) if game else [],
        'my_teams': [{'name': t.name, 'slug': t.slug, 'recruit_url': _team_manage_url(t)} for t in my_teams],
        'career': career,
        'is_listed': bool(career and career.lft_enabled and career.recruiter_visibility == 'PUBLIC'
                          and career.career_status in ('LOOKING', 'FREE_AGENT')),
        'passports': _public_passport_options(user),
        'availability_choices': CareerProfile._meta.get_field('availability').choices,
        'seo': build_seo(
            title=brand_copy('Find a team | [[brand]]'),
            description=brand_copy('Teams on [[brand]] that need players, and players looking for a team. Filter by game, role, rank, region and platform.'),
            path='/teams/find/',
            noindex=bool(request.GET),
            schema=breadcrumb_schema([('Home', '/'), ('Teams', '/teams/'), ('Find a team', '/teams/find/')]),
        ),
    }
    return render(request, 'organizations/teams/find_team.html', context)
