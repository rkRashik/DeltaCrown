"""Admin page: add a player (new or existing) to a team and/or a tournament in one form."""
from __future__ import annotations

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.tournaments.models import Tournament
from apps.tournaments.services import player_enrollment

CLOSED = (Tournament.COMPLETED, Tournament.CANCELLED, Tournament.ARCHIVED)


def _choices():
    from apps.organizations.models import Team
    # shortcut: full lists in plain selects; switch to admin autocomplete when they pass a few hundred rows.
    return {
        'teams': Team.objects.filter(status='ACTIVE').order_by('name').only('id', 'name', 'game_id'),
        'tournaments': Tournament.objects.exclude(status__in=CLOSED).select_related('game')
                                         .order_by('-created_at').only('id', 'name', 'status', 'participation_type', 'game__display_name')[:200],
    }


def add_player_view(request):
    if not (request.user.is_superuser or request.user.has_perm('accounts.add_user')):
        raise PermissionDenied
    from apps.organizations.models import Team
    ctx = {**admin.site.each_context(request), 'title': 'Add player', **_choices(), 'form': request.POST or request.GET}
    if request.method == 'POST':
        post = request.POST
        team = Team.objects.filter(pk=post.get('team')).first() if post.get('team', '').isdigit() else None
        tournament = Tournament.objects.select_related('game').filter(pk=post.get('tournament')).first() if post.get('tournament', '').isdigit() else None
        try:
            result = player_enrollment.enroll(
                request.user, username=post.get('username', ''), email=post.get('email', ''),
                team=team, slot=post.get('slot', 'STARTER'), tournament=tournament,
                game_id=post.get('game_id', ''), ign=post.get('ign', ''), confirm=post.get('confirm') == 'on',
            )
        except player_enrollment.EnrollError as exc:
            ctx['error'] = str(exc)
            return render(request, 'admin/tournaments/add_player.html', ctx)
        reg = result['registration']
        query = f"?done={result['user'].pk}&new={int(result['created'])}"
        query += f"&team={team.pk}&joined={int(bool(result['joined_team']))}" if team else ''
        query += f"&tournament={tournament.pk}&reg={reg.status if reg else 'exists'}" if tournament else ''
        return redirect(reverse('admin_add_player') + query)
    done = request.GET.get('done', '')
    if done.isdigit():
        from django.contrib.auth import get_user_model
        ctx['done_user'] = get_user_model().objects.filter(pk=done).first()
    return render(request, 'admin/tournaments/add_player.html', ctx)
