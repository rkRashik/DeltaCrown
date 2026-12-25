"""
Tournament Operations Center (TOC) — Main Entry View.

Single entry-point CBV that renders the SPA shell.
All subsequent data loading happens via AJAX (TOC API, future sprints).

Sprint 0 — Foundation Shell
PRD: §1.2, §1.3 (TOC Architecture, Tab Structure)
Tracker: S0-B3
"""

import json

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.serializers.json import DjangoJSONEncoder
from django.http import Http404
from django.urls import reverse
from django.views.generic import TemplateView

from apps.common.game_poster_preview import fast_game_card, static_poster
from apps.tournaments.api.toc.settings_service import TOCSettingsService
from apps.tournaments.models.tournament import Tournament
from apps.tournaments.services import duo_service, registration_method
from apps.tournaments.services.lifecycle_service import TournamentLifecycleService
from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker


STANDINGS_FORMATS = ('group_playoff', 'round_robin', 'swiss', 'battle_royale')

# One plain sentence per screen: the menu tooltip and the line under the screen title.
SCREENS = {
    'overview': ('Overview', 'layout-dashboard', "What needs you now, and how the event is going"),
    'participants': ('Participants', 'users', "Everyone who signed up: approve, reject or move to the waitlist"),
    'payments': ('Payments', 'wallet', "Check entry fee payments before approving players"),
    'checkin': ('Check-in', 'user-check', "Who has checked in before matches start"),
    'rosters': ('Lineups', 'users-round', "Who plays in every team, captains and substitutes"),
    'matches': ('Matches', 'swords', "Every match: results, scores and match rooms"),
    'schedule': ('Schedule', 'calendar', "When each round and match is played"),
    'brackets': ('Bracket', 'git-branch', "Choose the format, draw groups and make the bracket"),
    'standings': ('Standings', 'list-ordered', "Points and rankings"),
    'disputes': ('Disputes', 'scale', "Result disagreements waiting for your decision"),
    'lobby': ('Match rooms', 'key-round', "Room codes for upcoming matches, and match room rules"),
    'match-stats': ('Stats', 'bar-chart-3', "Leader boards, match endings and player stats"),
    'announcements': ('Announcements', 'megaphone', "Post news to players and the event page"),
    'notifications': ('Automatic messages', 'bell', "What players are told without you doing anything"),
    'public-hub-config': ('Page layout', 'monitor-smartphone', "What visitors see on the event page"),
    'rules': ('Rules', 'book-open', "Rules and info players read before joining"),
    'streams': ('Live streams', 'tv', "Your channels, and which match is on which stream"),
    'clips': ('Media', 'film', "Player videos: review, link to a match and publish"),
    'fan-predictions': ('Fan predictions', 'pie-chart', "Let fans guess match winners"),
    'match-center': ('Match page', 'monitor-play', "What the public match page shows"),
    'prizes': ('Prizes', 'trophy', "Prize pool and how it is split"),
    'results-achievements': ('Results and awards', 'award', "Final placings, awards and payouts"),
    'settings': ('Settings', 'settings', "Dates, format, entry and other event settings"),
    'analytics': ('Analytics', 'chart-line', "Sign-ups, matches and money in numbers"),
    'logs': ('Activity log', 'activity', "Who changed what, and when"),
}
# Tools that are pages of their own: label, icon, hint, URL name.
TOOL_PAGES = {
    'registration-method': ('Ways to join', 'link', "Quick Join, the registration form and Google Forms", 'toc:registration_method'),
    'registration-form': ('Registration form', 'clipboard-list', "Questions players answer when they join", 'toc:form_configuration'),
    'in-game': ('In-game pools', 'gamepad-2', "Draw, rooms and results for games played outside OwnLobby", 'toc:competition'),
}
MENU = {
    'workspace': ('Overview', 'layout-dashboard', ('overview',)),
    'registration': ('Players', 'users', ('participants', 'payments', 'checkin', 'rosters', 'registration-method', 'registration-form')),
    'competition': ('Competition', 'swords', ('matches', 'schedule', 'brackets', 'standings', 'disputes', 'lobby', 'match-stats', 'in-game')),
    'communication': ('Messages', 'message-square', ('announcements', 'notifications')),
    'event-page': ('Event page', 'panels-top-left', ('public-hub-config', 'rules', 'streams', 'clips', 'fan-predictions', 'match-center')),
    'rewards': ('Prizes', 'trophy', ('prizes', 'results-achievements')),
    'settings': ('Settings', 'settings-2', ('settings', 'analytics', 'logs')),
}


def workspace_shell(request, tournament, active=''):
    """Menu, permissions and event switcher shared by the TOC and its tool pages."""
    from apps.tournaments.api.toc.rbac_service import TOCRBACService
    from apps.tournaments.services.format_strategy import format_has_strategy, get_strategy
    from apps.tournaments.services.staff_permission_checker import accessible_tournaments

    t, user, game = tournament, request.user, tournament.game
    permissions = TOCRBACService(t).get_user_permissions(user)
    capabilities = permissions['capabilities'] or ['view_all']
    full = 'full_access' in capabilities
    fmt = getattr(t, 'format', '')
    is_solo = getattr(t, 'participation_type', 'team') == 'solo'

    hidden = set()
    if is_solo:
        hidden.add('rosters')
    else:
        hidden.add('in-game')
    if not fmt:
        hidden.add('brackets')
    if fmt not in STANDINGS_FORMATS:
        hidden.add('standings')
    if fmt == 'battle_royale':  # leader boards and match endings are for versus formats (TCR-19)
        hidden.add('match-stats')
    if is_solo and not getattr(game, 'has_servers', False) and getattr(game, 'category', 'OTHER') not in ('FPS', 'MOBA', 'BR', 'SPORTS'):
        hidden.add('lobby')
    if not (user.is_superuser or t.organizer_id == user.id):
        hidden.add('logs')
    if not (full or 'edit_settings' in capabilities):
        hidden |= {'registration-method', 'registration-form'}
    if not (full or {'manage_brackets', 'edit_settings'} & set(capabilities)):
        hidden.add('in-game')

    # Every format gets a competition-structure screen; its name follows the format.
    labels = {
        'round_robin': {'brackets': 'League table'},
        'swiss': {'brackets': 'Swiss rounds'},
        'battle_royale': {'brackets': 'Lobby scores'},
    }.get(fmt, {})
    if fmt and format_has_strategy(fmt):
        labels = {**labels, **get_strategy(fmt).get_toc_tab_labels()}

    hub = reverse('toc:hub', kwargs={'slug': t.slug})
    # Menu follows the event: match day puts the competition first, a finished event puts results first.
    order = {
        Tournament.LIVE: ('workspace', 'competition', 'communication', 'event-page', 'registration', 'rewards', 'settings'),
        Tournament.COMPLETED: ('workspace', 'rewards', 'event-page', 'competition', 'communication', 'registration', 'settings'),
    }.get(t.status, ('workspace', 'registration', 'competition', 'communication', 'rewards', 'event-page', 'settings'))
    tabs, groups = [], []
    for key in order:
        name, icon, screens = MENU[key]
        items = []
        for screen in screens:
            if screen in hidden:
                continue
            if screen in TOOL_PAGES:
                label, screen_icon, hint, url_name = TOOL_PAGES[screen]
                items.append({'id': screen, 'label': label, 'icon': screen_icon, 'hint': hint, 'page': True,
                              'url': reverse(url_name, kwargs={'slug': t.slug})})
                continue
            label, screen_icon, hint = SCREENS[screen]
            tab = {'id': screen, 'label': labels.get(screen, label), 'icon': screen_icon, 'hint': hint, 'group': name,
                   'url': f'{hub}#{screen}', 'template': f'tournaments/toc/screens/{screen}.html',
                   'allowed': permissions['tabs'] == '*' or screen in permissions['tabs']}
            tabs.append(tab)
            if tab['allowed']:
                items.append(tab)
        if items:
            groups.append({'id': key, 'label': name, 'icon': icon, 'tabs': items, 'active': any(i['id'] == active for i in items)})
    return {
        'tournament': t,
        'toc_tabs': tabs,
        'workspace_groups': groups,
        'workspace_active': active,
        'workspace_title': next((i['label'] for g in groups for i in g['tabs'] if i['id'] == active), 'Overview'),
        'user_capabilities': capabilities,
        'workspace_other_events': (
            accessible_tournaments(user).exclude(pk=t.pk).select_related('game').order_by('-tournament_start', 'name')
        ),
    }


class TOCView(LoginRequiredMixin, TemplateView):
    """
    Tournament Operations Center — organizer SPA shell.

    Permissions:
    - User must be authenticated (LoginRequiredMixin)
    - User must be the tournament organizer OR a staff/superuser
    - Future sprints add granular RBAC (S10)

    Context:
    - tournament: The Tournament object
    - game: The Game object (for theming)
    - game_slug: Game slug for [data-game] attribute
    - game_colors: Dict of primary/secondary/accent colors
    - status: Tournament status string
    - is_organizer: True if current user owns the tournament
    - toc_tabs: Ordered list of tab definitions for sidebar
    """

    template_name = 'tournaments/toc/base.html'

    def get_tournament(self):
        slug = self.kwargs.get('slug')
        try:
            return Tournament.objects.select_related('game', 'organizer').get(
                slug=slug
            )
        except Tournament.DoesNotExist:
            raise Http404(f'Tournament not found: {slug}')

    def check_permission(self, tournament, user):
        """Verify user has organizer-level or staff-level access."""
        return StaffPermissionChecker(tournament, user).can_access_organizer_hub()

    def _load(self, request):
        tournament = self.get_tournament()
        if not self.check_permission(tournament, request.user):
            raise Http404('Not authorized')
        try:
            TournamentLifecycleService.auto_advance(tournament)
            tournament.refresh_from_db(fields=['status'])
        except Exception:
            pass
        return tournament

    def get(self, request, *args, **kwargs):
        self.tournament = self._load(request)
        self.show_onboarding = request.GET.get('onboarding') == 'true'
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        t = self.tournament
        game = t.game

        ctx['tournament'] = t
        ctx['game'] = game
        ctx['game_name'] = getattr(game, 'name', '') if game else ''
        ctx['game_slug'] = game.slug if game else 'default'
        ctx['game_category'] = getattr(game, 'category', 'OTHER') if game else 'OTHER'
        ctx['game_type'] = getattr(game, 'game_type', 'TEAM_VS_TEAM') if game else 'TEAM_VS_TEAM'
        ctx['game_id_label'] = getattr(game, 'game_id_label', 'Game ID') if game else 'Game ID'
        ctx['tournament_mode'] = getattr(t, 'mode', 'online')
        from apps.tournaments.models.registration import Registration
        from apps.tournaments.services.round_naming import is_playoff_cross_group_mode
        cfg_dict = t.config if isinstance(t.config, dict) else {}
        play_in_cfg = cfg_dict.get('play_in_stage') if isinstance(cfg_dict.get('play_in_stage'), dict) else {}
        ctx['playoff_cross_group'] = is_playoff_cross_group_mode(t)
        ctx['play_in_enabled'] = bool(play_in_cfg.get('enabled'))
        ctx['confirmed_count'] = Registration.objects.filter(
            tournament=t, status=Registration.CONFIRMED, is_deleted=False,
        ).count()
        ctx['game_colors'] = {
            'primary': getattr(game, 'primary_color', '#3B82F6') or '#3B82F6',
            'secondary': getattr(game, 'secondary_color', '#8B5CF6') or '#8B5CF6',
            'accent': getattr(game, 'accent_color', '#06B6D4') or '#06B6D4',
            'primary_rgb': getattr(game, 'primary_color_rgb', '59, 130, 246') if game else '59, 130, 246',
        }
        ctx['status'] = getattr(t, 'get_effective_status', lambda: t.status)()
        ctx['effective_status_display'] = dict(Tournament.STATUS_CHOICES).get(
            ctx['status'], t.get_status_display()
        )
        ctx['is_organizer'] = (t.organizer_id == self.request.user.id)
        ctx['is_frozen'] = bool((t.config or {}).get('frozen'))
        ctx['is_official'] = getattr(t, 'is_official', False)
        ctx['can_view_logs'] = bool(
            self.request.user.is_superuser
            or t.organizer_id == self.request.user.id
        )

        user = self.request.user
        ctx.update(workspace_shell(self.request, t, 'overview'), toc_is_hub=True)

        participation = getattr(t, 'participation_type', 'team')
        is_solo = participation == 'solo'
        fmt = getattr(t, 'format', '')
        # Tree-style knockout brackets (for legacy template/JS that check has_brackets).
        has_brackets = fmt in ('single_elimination', 'double_elimination', 'group_playoff')
        # Backwards compatibility for templates/JS that still read has_groups.
        has_standings = has_groups = fmt in STANDINGS_FORMATS
        from apps.tournaments.services.format_strategy import format_has_strategy, get_strategy
        strategy = get_strategy(fmt) if fmt and format_has_strategy(fmt) else None
        format_primary_surface = strategy.get_primary_surface_name() if strategy else 'Bracket'
        format_hub_ui = strategy.get_hub_ui() if strategy else {}
        ctx['participation_type'] = participation
        ctx['is_solo'] = is_solo
        ctx['has_brackets'] = has_brackets
        ctx['has_groups'] = has_groups
        ctx['has_standings'] = has_standings
        ctx['tournament_format'] = fmt
        ctx['format_primary_surface'] = format_primary_surface
        ctx['format_hub_ui'] = format_hub_ui
        ctx['current_stage'] = t.get_current_stage() if hasattr(t, 'get_current_stage') else ''

        # Match the settings API boundary when embedding a fallback payload.
        initial_settings = {}
        if StaffPermissionChecker(t, user).can_edit_settings():
            try:
                initial_settings = TOCSettingsService.get_settings(t)
            except Exception:
                pass
        ctx['toc_initial_settings_json'] = json.dumps(initial_settings, cls=DjangoJSONEncoder)

        config = t.config if isinstance(t.config, dict) else {}
        detail_widgets = config.get('detail_widgets') if isinstance(config.get('detail_widgets'), dict) else {}
        verification_policy = config.get('verification_policy') if isinstance(config.get('verification_policy'), dict) else {}
        ctx['toc_initial_detail_widgets_json'] = json.dumps(detail_widgets, cls=DjangoJSONEncoder)
        ctx['toc_verification_policy_json'] = json.dumps(verification_policy, cls=DjangoJSONEncoder)
        ctx['show_onboarding'] = t.status == Tournament.DRAFT and getattr(self, 'show_onboarding', False)
        ctx['toc_onboarding_bootstrap_json'] = json.dumps({
            "slug": t.slug,
            "enabled": ctx['show_onboarding'],
            "forceOpen": ctx['show_onboarding'],
            "isDraft": (t.status == 'draft'),
        }, cls=DjangoJSONEncoder)
        ctx['toc_detail_page_url'] = reverse('tournaments:detail', kwargs={'slug': t.slug})
        ctx['workspace_art'] = t.banner_image.url if t.banner_image else (
            fast_game_card(game) or static_poster(game.slug) if game else ''
        )
        ctx['workspace_entry_type'] = 'Duo' if duo_service.is_duo(t) else ('Solo' if is_solo else 'Team')
        if 'full_access' in ctx['user_capabilities'] or 'edit_settings' in ctx['user_capabilities']:
            ctx['workspace_registration_url'] = reverse('toc:registration_method', kwargs={'slug': t.slug})
        if 'full_access' in ctx['user_capabilities'] and is_solo:
            ctx['workspace_quick_ops_url'] = reverse('toc:quick', kwargs={'slug': t.slug})
            ctx['workspace_competition_url'] = reverse('toc:competition', kwargs={'slug': t.slug})
        if ctx['status'] not in (Tournament.DRAFT, Tournament.PENDING_APPROVAL):
            public_url = self.request.build_absolute_uri(ctx['toc_detail_page_url'])
            ctx['workspace_public_url'] = public_url
            if ctx['status'] in (Tournament.PUBLISHED, Tournament.REGISTRATION_OPEN):
                method = registration_method.get_method(t)
                links = []
                if method[registration_method.QUICK]:
                    quick_url = registration_method.quick_url(t)
                    if quick_url:
                        ctx['workspace_quick_url'] = self.request.build_absolute_uri(quick_url)
                        links.append({'label': 'Quick Join', 'url': ctx['workspace_quick_url']})
                if method[registration_method.FORM]:
                    form_url = self.request.build_absolute_uri(registration_method.form_url(t))
                    links.append({'label': 'OwnLobby registration form', 'url': form_url})
                if method[registration_method.GOOGLE_FORM] and method['google_form_url']:
                    try:
                        form_url = registration_method.clean_google_form_url(method['google_form_url'])
                    except ValueError:
                        pass
                    else:
                        links.append({'label': 'Google Form', 'url': form_url})
                ctx['workspace_registration_links'] = links
                if ctx['status'] == Tournament.REGISTRATION_OPEN:
                    ctx['workspace_invitation'] = f"Join {t.name} on OwnLobby.\n{public_url}"
        ctx['toc_tournament_hub_url'] = reverse('tournaments:tournament_hub', kwargs={'slug': t.slug})
        ctx['toc_detail_widgets_save_url'] = reverse('tournaments:detail_widgets_save', kwargs={'slug': t.slug})
        ctx['toc_match_center_api_url'] = reverse('toc_api:match-center-config', kwargs={'slug': t.slug})
        ctx['toc_match_center_public_url_template'] = reverse(
            'tournaments:match_detail',
            kwargs={'slug': t.slug, 'match_id': 0},
        ).replace('/0/', '/__MATCH_ID__/')

        return ctx


class TOCFormConfigurationView(TOCView):
    """Dedicated modern page for organizer form configuration management."""

    template_name = 'tournaments/toc/form_configuration.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(workspace_shell(self.request, self.tournament, 'registration-form'), toc_is_hub=False)
        return ctx


class TOCRegistrationMethodView(TOCView):
    """Organizer turns on any mix of Quick Join, the OwnLobby form and a Google Form (CL-02)."""

    template_name = 'tournaments/toc/registration_method.html'

    def _page(self, request, tournament, **extra):
        from django.shortcuts import render
        from apps.tournaments.services import registration_method as rm
        from apps.tournaments.services.quick_join_service import quick_mode
        method = extra.pop('posted', None) or rm.get_method(tournament)
        link = rm.active_link(tournament)
        ctx = {
            'tournament': tournament,
            'method': method,
            'link': link,
            'quick_url': request.build_absolute_uri(rm.quick_url(tournament)) if link else '',
            'form_url': request.build_absolute_uri(rm.form_url(tournament)),
            'public_url': request.build_absolute_uri(reverse('tournaments:detail', kwargs={'slug': tournament.slug})),
            'needs_full_form': quick_mode(tournament) == 'full_form',
            'saved': request.GET.get('saved') == '1',
            **workspace_shell(request, tournament, 'registration-method'),
        }
        ctx.update(extra)
        return render(request, self.template_name, ctx)

    def get(self, request, *args, **kwargs):
        return self._page(request, self._load(request))

    def post(self, request, *args, **kwargs):
        from django.shortcuts import redirect
        from apps.tournaments.services import registration_method as rm
        tournament = self._load(request)
        if not StaffPermissionChecker(tournament, request.user).can_edit_settings():
            raise Http404('Not authorized')
        posted = {m: request.POST.get(m) == 'on' for m in rm.MODES}
        posted.update(default=request.POST.get('default', ''), google_form_url=request.POST.get('google_form_url', ''))
        try:
            rm.set_method(tournament, request.user, **posted, new_link=request.POST.get('new_link') == '1')
        except ValueError as exc:
            return self._page(request, tournament, error=str(exc), posted=posted)
        return redirect(reverse('toc:registration_method', kwargs={'slug': tournament.slug}) + '?saved=1')


class TOCResponseImportView(TOCRegistrationMethodView):
    """Upload a Google Form CSV export, preview what would happen per row, then import on confirm."""

    template_name = 'tournaments/toc/response_import.html'

    def _key(self, tournament):
        return f'cl_import_{tournament.id}'

    def _render(self, request, tournament, **ctx):
        from django.shortcuts import render
        return render(request, self.template_name, {**workspace_shell(request, tournament, 'registration-method'), **ctx})

    def get(self, request, *args, **kwargs):
        tournament = self._load(request)
        request.session.pop(self._key(tournament), None)
        return self._render(request, tournament, solo=tournament.participation_type == tournament.SOLO)

    def post(self, request, *args, **kwargs):
        from apps.tournaments.services import response_import as ri
        tournament = self._load(request)
        if not StaffPermissionChecker(tournament, request.user).can_manage_registrations():
            raise Http404('Not authorized')
        if tournament.participation_type != tournament.SOLO:
            return self._render(request, tournament, error='Response import is for solo tournaments.')
        key = self._key(tournament)
        step = request.POST.get('step', '')
        columns = ri.columns_for(tournament)
        if step == 'upload':
            try:
                headers, rows = ri.read_csv(request.FILES['file']) if 'file' in request.FILES else (None, None)
            except ri.ResponseImportError as exc:
                return self._render(request, tournament, solo=True, error=str(exc))
            if headers is None:
                return self._render(request, tournament, solo=True, error='Choose the CSV file first.')
            request.session[key] = {'headers': headers, 'rows': rows}
            mapping = ri.guess_mapping(headers, columns)
        else:
            stored = request.session.get(key)
            if not stored:
                return self._render(request, tournament, solo=True, error='Upload the file again.')
            headers, rows = stored['headers'], stored['rows']
            mapping = {}
            for col in columns:
                raw = request.POST.get(f'col_{col["key"]}', '')
                if raw.isdigit() and int(raw) < len(headers):
                    mapping[col['key']] = int(raw)
        missing = [c['label'] for c in columns if c['required'] and c['key'] not in mapping]
        entries = ri.preview(tournament, rows, mapping) if not missing else []
        if step == 'import' and not missing:
            selected = {int(r) for r in request.POST.getlist('row') if r.isdigit()}
            result = ri.run_import(request.user, tournament, entries, selected, confirm=request.POST.get('confirm') == 'on')
            request.session.pop(key, None)
            return self._render(request, tournament, result=result)
        counts = {}
        for e in entries:
            counts[e['status']] = counts.get(e['status'], 0) + 1
        return self._render(request, tournament, solo=True, preview=True, headers=headers, columns=columns,
                            mapping=mapping, missing=missing, entries=entries, counts=counts,
                            importable=sum(counts.get(s, 0) for s in ri.IMPORTABLE),
                            problems=len(entries) - sum(counts.get(s, 0) for s in (*ri.IMPORTABLE, ri.REGISTERED)))
