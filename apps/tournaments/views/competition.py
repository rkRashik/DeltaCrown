"""Community competition pages (CL-03, ADR-017): organizer operations, the player's Play page, the lobby guard."""
from __future__ import annotations

import re
from datetime import datetime
from functools import wraps

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from apps.tournaments.models import Match, Tournament
from apps.tournaments.services import bracket_screenshot, competition_service as cs
from apps.tournaments.services import duo_service as duo
from apps.tournaments.services.screenshot_utils import ScreenshotConfigError, ScreenshotError
from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker
from apps.tournaments.views.quick_join import _hero_image
from apps.tournaments.views.toc import TOCRegistrationMethodView, workspace_shell

EVIDENCE_CHOICES = [('off', 'Off'), ('optional', 'Optional'), ('required', 'Required')]
NOTES = {'duo': 'Duo setting saved.', 'pair': 'Pair made.', 'setup': 'Setup saved.', 'draw': 'Pools drawn.', 'reset': 'Draw reset.', 'room': 'Room saved.',
         'pairs': 'Pairs saved.', 'result': 'Result saved.', 'results': 'Results saved.'}


def _int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _opened_at(value):
    """The organizer's 'created in game' time (local), or None to keep or default it."""
    try:
        return timezone.make_aware(datetime.fromisoformat(value), timezone.get_current_timezone()) if value else None
    except ValueError:
        raise cs.CompetitionError('Pick when the in-game tournament was created.')


class TOCCompetitionView(TOCRegistrationMethodView):
    """Setup, draw, in-game rooms, pair import and result entry on one mobile page."""

    template_name = 'tournaments/toc/competition.html'

    def check_permission(self, tournament, user):
        return super().check_permission(tournament, user) and StaffPermissionChecker(tournament, user).has_any(
            ['manage_brackets', 'edit_settings'],
        )


    def _page(self, request, tournament, **extra):
        data = cs.board(tournament)
        players = len(cs.confirmed_roster(tournament))
        try:
            plan, plan_error = cs.layout(tournament, players), ''
        except cs.CompetitionError as exc:
            plan, plan_error = None, str(exc)
        return render(request, self.template_name, {
            **workspace_shell(request, tournament, 'in-game'), 'board': data, 'config': data['config'], 'players': players,
            'plan': plan, 'plan_error': plan_error, 'solo': tournament.participation_type == tournament.SOLO,
            'note': NOTES.get(request.GET.get('ok', '')),
            'evidence_choices': EVIDENCE_CHOICES,
            'duo_on': duo.is_duo(tournament), 'waiting': duo.waiting_for_partner(tournament), **extra,
        })

    def post(self, request, *args, **kwargs):
        tournament = self._load(request)
        step = request.POST.get('step', '')
        required_capability = 'edit_settings' if step in ('duo', 'setup') else 'manage_brackets'
        if not StaffPermissionChecker(tournament, request.user).has_permission(required_capability):
            raise Http404('Not authorized')
        if step == 'read':
            return self._read(request, tournament)
        anchor = re.sub(r'[^\w-]', '', request.POST.get('at', ''))[:24]
        try:
            if tournament.participation_type != tournament.SOLO:
                raise cs.CompetitionError('Pools are for solo tournaments.')
            self._apply(request, tournament, step)
        except (cs.CompetitionError, duo.DuoError) as exc:
            return self._page(request, tournament, error=str(exc))
        url = reverse('toc:competition', kwargs={'slug': tournament.slug}) + f'?ok={step}'
        return redirect(url + (f'#{anchor}' if anchor else ''))

    def _read(self, request, tournament):
        """What a screenshot of the in-game bracket says, as JSON for the page to fill its forms with. Saves nothing."""
        block = next((b for b in cs.board(tournament)['blocks'] if b['key'] == request.POST.get('block') and b['external']), None)
        upload = request.FILES.get('screenshot')
        if not block or not block['players'] or not upload:
            return JsonResponse({'error': 'Choose a screenshot first.'}, status=400)
        if upload.size > bracket_screenshot.MAX_BYTES or not (upload.content_type or '').startswith('image/'):
            return JsonResponse({'error': 'Use a picture of up to 8 MB.'}, status=400)
        try:
            return JsonResponse(bracket_screenshot.read(tournament, {p['id']: p['name'] for p in block['players']}, upload.read(), upload.content_type))
        except ScreenshotConfigError:
            return JsonResponse({'error': 'Reading screenshots is not switched on. Enter it by hand.'}, status=503)
        except ScreenshotError:
            return JsonResponse({'error': 'The screenshot could not be read. Try a clearer one, or enter it by hand.'}, status=422)

    def _apply(self, request, tournament, step):
        post, user = request.POST, request.user
        if step == 'duo':
            duo.set_duo(tournament, post.get('duo') == 'on')
        elif step == 'pair':
            duo.pair_players(tournament, user, _int(post.get('first'), 0), _int(post.get('second'), 0))
        elif step == 'setup':
            cs.set_config(tournament, pool_size=_int(post.get('pool_size'), 0), final_ops=post.get('final_ops', ''),
                          lobby=post.get('lobby') == 'on', evidence=post.get('evidence', ''),
                          third_place=post.get('third_place') == 'on')
        elif step == 'draw':
            cs.make_draw(tournament, user)
        elif step == 'reset':
            cs.reset_draw(tournament, user, post.get('reason', ''))
        elif step == 'room':
            notes = post.get('settings', '').strip()[:500]
            cs.save_room(tournament, user, post.get('block', ''), game_tournament_id=post.get('game_tournament_id', ''),
                         password=post.get('password', ''), opened_at=_opened_at(post.get('opened_at', '')),
                         game_settings={'notes': notes} if notes else {})
        elif step == 'pairs':
            count = _int(post.get('count'), 0)
            pairs = [[_int(post.get(f'a{i}')), _int(post.get(f'b{i}'))] for i in range(min(count, 8))]
            if any(None in pair for pair in pairs):
                raise cs.CompetitionError('Pick both players for every pair.')
            cs.import_pairs(tournament, user, post.get('block', ''), pairs)
        elif step == 'results':
            rows = zip(*(map(_int, post.getlist(key)) for key in ('a', 'b', 's1', 's2', 'p1', 'p2')))
            if not cs.record_results(tournament, user, post.get('block', ''), list(rows)[:8], evidence=request.FILES.get('evidence')):
                raise cs.CompetitionError('Every match on the screenshot already has a result.')
        elif step == 'result':
            match = Match.objects.filter(pk=_int(post.get('match')), tournament=tournament).first()
            if not match:
                raise cs.CompetitionError('Unknown match.')
            kind = post.get('kind', 'score')
            s1, s2 = _int(post.get('s1'), -1), _int(post.get('s2'), -1)
            p1, p2 = _int(post.get('p1')), _int(post.get('p2'))
            winner = _int(post.get('winner'))
            pens = None
            if kind == 'score' and (s1 < 0 or s2 < 0):
                raise cs.CompetitionError('Enter both scores.')
            if kind == 'score' and s1 == s2:
                if p1 is None or p2 is None or p1 == p2:
                    raise cs.CompetitionError('Level score: enter the penalty score (it cannot be level).')
                pens, winner = (p1, p2), 1 if p1 > p2 else 2
            cs.record_result(tournament, user, match, kind=kind, score1=s1, score2=s2, winner_side=winner,
                             pens=pens, evidence=request.FILES.get('evidence'))
        else:
            raise cs.CompetitionError('Unknown action.')


class PlayView(LoginRequiredMixin, View):
    """The player's view of an external competition: their pool, in-game room and current match."""

    def get(self, request, slug):
        tournament = get_object_or_404(Tournament, slug=slug)
        draw = cs.active_draw(tournament)
        mine = cs.participant_id(tournament, request.user)
        staff = cs.is_staff(tournament, request.user)
        if mine is None and not staff:
            raise Http404('Not in this tournament')
        block = None
        if draw and mine is not None:
            block = next((b for b, ids in draw.pools.items() if mine in ids), None)
        matches = list(Match.objects.filter(Q(participant1_id=mine) | Q(participant2_id=mine), tournament=tournament,
                                            is_deleted=False).order_by('round_number', 'match_number')
                       ) if mine is not None else []
        current = next((m for m in matches if m.state not in (Match.COMPLETED, Match.FORFEIT, Match.CANCELLED)), None)
        stage = block
        if current and draw and cs.block_of_match(tournament, draw, current) == cs.FINAL:
            stage = cs.FINAL
        external = bool(draw) and stage is not None and (stage != cs.FINAL or cs.final_is_external(tournament, draw))
        room = tournament.external_rooms.filter(block=stage).first() if external else None
        show_room = bool(room) and cs.can_see_room(tournament, request.user, stage, draw)
        return render(request, 'tournaments/quick_join/play.html', {
            'tournament': tournament, 'draw': draw, 'stage': stage, 'external': external,
            'stage_label': 'Final stage' if stage == cs.FINAL else (f'Pool {stage}' if stage else ''),
            'room': room if show_room else None, 'room_state': cs.room_state(room) if show_room else 'unset',
            'awaiting': bool(draw and stage and cs.awaiting_pairs(tournament, draw, stage)),
            'current': current, 'opponent': _opponent(current, mine), 'mine': mine,
            'history': [m for m in matches if m is not current],
            'lobby': cs.lobby_enabled(tournament), 'staff': staff, 'hero_image': _hero_image(tournament),
        })


def _opponent(match, mine):
    if not match:
        return ''
    return match.participant2_name if match.participant1_id == mine else match.participant1_name


def lobby_guard(view):
    """With the OwnLobby match room off, players are sent to the Play page; staff keep full access."""
    @wraps(view)
    def wrapped(request, slug, *args, **kwargs):
        tournament = Tournament.objects.filter(slug=slug).first()
        if tournament and not cs.lobby_enabled(tournament) and not cs.is_staff(tournament, request.user):
            if request.method in ('GET', 'HEAD'):
                return redirect('tournaments:play', slug=slug)
            return JsonResponse({'success': False, 'error': 'The organizer records results for this tournament.'},
                                status=403)
        return view(request, *args, slug=slug, **kwargs)
    return wrapped


class TOCPostsView(TOCRegistrationMethodView):
    """Messages the organizer copies into a Messenger or WhatsApp group (CL-05)."""

    template_name = 'tournaments/toc/posts.html'
    http_method_names = ['get', 'head', 'options']

    def check_permission(self, tournament, user):
        return super().check_permission(tournament, user) and StaffPermissionChecker(tournament, user).has_any(
            ['make_announcements', 'manage_registrations', 'edit_settings'],
        )

    def _page(self, request, tournament, **extra):
        from apps.tournaments.services import registration_method as rm
        from apps.tournaments.services.share_posts import posts
        page_url = request.build_absolute_uri(reverse('tournaments:detail', kwargs={'slug': tournament.slug}))
        join_url = request.build_absolute_uri(rm.quick_url(tournament)) if rm.active_link(tournament) else ''
        return render(request, self.template_name, {
            **workspace_shell(request, tournament, 'posts'), 'page_url': page_url, 'join_url': join_url,
            'posts': posts(tournament, join_url=join_url or page_url, page_url=page_url),
        })
