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

        # Inject user capabilities for frontend RBAC enforcement
        user = self.request.user
        if user.is_superuser or t.organizer_id == user.id:
            ctx['user_capabilities'] = ['full_access']
        else:
            from apps.tournaments.models.staffing import TournamentStaffAssignment
            assignments = TournamentStaffAssignment.objects.filter(
                tournament=t, user=user, is_active=True,
            ).select_related('role')
            caps = set()
            for a in assignments:
                role_caps = getattr(a.role, 'capabilities', {}) or {}
                for cap_name, enabled in role_caps.items():
                    if enabled:
                        caps.add(cap_name)
            ctx['user_capabilities'] = sorted(caps) if caps else ['view_all']

        # Tab definitions for sidebar rendering — context-aware
        participation = getattr(t, 'participation_type', 'team')
        is_solo = participation == 'solo'
        fmt = getattr(t, 'format', '')

        # Tree-style knockout brackets (for legacy template/JS that check has_brackets).
        has_brackets = fmt in ('single_elimination', 'double_elimination', 'group_playoff')
        # Standings tab — any format where points/rankings are primary.
        has_standings = fmt in ('group_playoff', 'round_robin', 'swiss', 'battle_royale')
        # Backwards compatibility for templates/JS that still read has_groups.
        has_groups = has_standings
        game_has_servers = getattr(game, 'has_servers', False) if game else False

        # Every format gets a competition-structure tab (brackets / league / lobbies).
        # Label and icon differ per format so the sidebar is always meaningful.
        _STRUCT_TAB: dict[str, tuple[str, str]] = {
            'single_elimination': ('Brackets',        'git-branch'),
            'double_elimination': ('Brackets',        'git-branch'),
            'group_playoff':      ('Brackets',        'git-branch'),
            'round_robin':        ('League Table',    'list-ordered'),
            'swiss':              ('Swiss Rounds',    'list-ordered'),
            'battle_royale':      ('Lobbies & Scoring', 'crosshair'),
        }
        _struct_label, _struct_icon = _STRUCT_TAB.get(fmt, ('Brackets', 'git-branch'))

        base_tabs = [
            {'id': 'overview', 'label': 'Overview', 'icon': 'layout-dashboard', 'group': 'Workspace'},
            {'id': 'participants', 'label': 'Participants', 'icon': 'users', 'group': 'Registration'},
        ]
        base_tabs.append({'id': 'payments', 'label': 'Payments', 'icon': 'wallet', 'group': 'Registration'})
        if not is_solo:
            base_tabs.append({'id': 'rosters', 'label': 'Rosters', 'icon': 'users-round', 'group': 'Registration'})
        base_tabs.append({'id': 'checkin', 'label': 'Check-in', 'icon': 'user-check', 'group': 'Registration'})
        if fmt:  # every format with a known competition structure gets this tab
            base_tabs.append({'id': 'brackets', 'label': _struct_label, 'icon': _struct_icon, 'group': 'Competition'})
        base_tabs.extend([
            {'id': 'matches', 'label': 'Matches', 'icon': 'swords', 'group': 'Competition'},
            {'id': 'schedule', 'label': 'Schedule', 'icon': 'calendar', 'group': 'Competition'},
            {'id': 'disputes', 'label': 'Disputes', 'icon': 'scale', 'group': 'Competition'},
        ])
        if has_standings:
            base_tabs.append({'id': 'standings', 'label': 'Standings', 'icon': 'trophy', 'group': 'Competition'})
        if fmt != 'battle_royale':  # leader boards, match endings, player stats, public sharing (TCR-19)
            base_tabs.append({'id': 'match-stats', 'label': 'Stats', 'icon': 'bar-chart-3', 'group': 'Competition'})
        # Show Lobbies for multiplayer/team games or when game has dedicated servers
        game_category = getattr(game, 'category', 'OTHER') if game else 'OTHER'
        show_lobby = game_has_servers or (not is_solo) or game_category in ('FPS', 'MOBA', 'BR', 'SPORTS')
        if show_lobby:
            base_tabs.append({'id': 'lobby', 'label': 'Lobbies', 'icon': 'server', 'group': 'Competition'})
        base_tabs.extend([
            {'id': 'announcements', 'label': 'Announcements', 'icon': 'megaphone', 'group': 'Communication'},
            {'id': 'notifications', 'label': 'Notifications', 'icon': 'bell', 'group': 'Communication'},
            {'id': 'prizes', 'label': 'Prize setup', 'icon': 'trophy', 'group': 'Rewards'},
            {'id': 'results-achievements', 'label': 'Results & Achievements', 'icon': 'award', 'group': 'Rewards'},
            {'id': 'public-hub-config', 'label': 'Public page layout', 'icon': 'monitor-smartphone', 'group': 'Event page'},
            {'id': 'streams', 'label': 'Streams', 'icon': 'tv', 'group': 'Event page'},
            {'id': 'clips', 'label': 'Media', 'icon': 'film', 'group': 'Event page'},
            {'id': 'rules', 'label': 'Rules & Info', 'icon': 'book-open', 'group': 'Event page'},
            {'id': 'fan-predictions', 'label': 'Fan predictions', 'icon': 'pie-chart', 'group': 'Event page'},
            {'id': 'match-center', 'label': 'Match page layout', 'icon': 'monitor-play', 'group': 'Event page'},
            {'id': 'settings', 'label': 'Settings', 'icon': 'settings', 'group': 'Settings and reporting'},
            {'id': 'analytics', 'label': 'Analytics', 'icon': 'bar-chart-3', 'group': 'Settings and reporting'},
        ])
        if ctx['can_view_logs']:
            base_tabs.append({'id': 'logs', 'label': 'Activity log', 'icon': 'activity', 'group': 'Settings and reporting'})

        # Phase 4: apply format-specific tab label overrides and inject UI metadata
        # via the strategy registry so each format can rename/relabel its tabs
        # without touching the template (e.g. "Matches" → "Fixtures" for RR).
        from apps.tournaments.services.format_strategy import (
            format_has_strategy,
            get_strategy,
        )
        format_primary_surface = 'Bracket'
        format_hub_ui = {}
        if fmt and format_has_strategy(fmt):
            _strategy = get_strategy(fmt)
            _label_overrides = _strategy.get_toc_tab_labels()
            for tab in base_tabs:
                if tab['id'] in _label_overrides:
                    tab['label'] = _label_overrides[tab['id']]
            format_primary_surface = _strategy.get_primary_surface_name()
            format_hub_ui = _strategy.get_hub_ui()

        # One plain sentence per screen, shown as the menu tooltip.
        tab_hints = {
            'overview': "What needs you now, and how the event is going",
            'participants': "Everyone who signed up: approve, reject or move to the waitlist",
            'payments': "Check entry fee payments before approving players",
            'rosters': "Team line-ups and substitutes",
            'checkin': "Who has checked in before matches start",
            'brackets': "Build and run the competition structure",
            'matches': "Every match: results, scores and match rooms",
            'schedule': "When each round and match is played",
            'disputes': "Result disagreements waiting for your decision",
            'standings': "Points and rankings",
            'match-stats': "Leader boards and player stats",
            'lobby': "Game lobbies and server details for players",
            'announcements': "Post news to players and the event page",
            'notifications': "Messages sent to players",
            'prizes': "Prize pool and how it is split",
            'results-achievements': "Final placings, awards and badges",
            'public-hub-config': "What visitors see on the event page",
            'streams': "Live stream links shown on the event page",
            'clips': "Player videos: review, link to a match and publish",
            'rules': "Rules and info players read before joining",
            'fan-predictions': "Let fans guess match winners",
            'match-center': "What the public match page shows",
            'settings': "Dates, format, entry and other event settings",
            'analytics': "Sign-ups, views and match numbers",
            'logs': "Who changed what, and when",
        }
        for tab in base_tabs:
            tab['hint'] = tab_hints.get(tab['id'], '')
        ctx['toc_tabs'] = base_tabs
        groups = {
            'workspace': ('Workspace', 'layout-dashboard', "Your event at a glance"),
            'registration': ('Registration', 'users', "Sign-ups, payments and check-in"),
            'competition': ('Competition', 'brackets', "Brackets, matches, schedule and results"),
            'communication': ('Communication', 'message-square', "Announcements and messages to players"),
            'rewards': ('Rewards', 'trophy', "Prizes, placings and awards"),
            'event-page': ('Event page', 'panels-top-left', "What the public sees: layout, streams and videos"),
            'settings': ('Settings and reporting', 'settings-2', "Event settings, numbers and activity"),
        }
        # Menu follows the event: match day puts the competition first, a finished event puts results first.
        order = {
            Tournament.LIVE: ('workspace', 'competition', 'communication', 'event-page', 'registration', 'rewards', 'settings'),
            Tournament.COMPLETED: ('workspace', 'rewards', 'event-page', 'competition', 'communication', 'registration', 'settings'),
        }.get(t.status, ('workspace', 'registration', 'competition', 'communication', 'rewards', 'event-page', 'settings'))
        ctx['workspace_groups'] = [
            {'id': key, 'label': groups[key][0], 'icon': groups[key][1], 'hint': groups[key][2],
             'tabs': [tab for tab in base_tabs if tab['group'] == groups[key][0]]}
            for key in order
        ]
        from apps.tournaments.services.staff_permission_checker import accessible_tournaments
        ctx['workspace_other_events'] = (
            accessible_tournaments(self.request.user).exclude(pk=t.pk)
            .select_related('game').order_by('-tournament_start', 'name')
        )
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
        return render(request, self.template_name, {'tournament': tournament, **ctx})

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
