"""TOC: what the public sees and how match stats work (TCR-19).

GET  /api/toc/<slug>/display-settings/  -> current choices plus the stat boards this game can show
POST /api/toc/<slug>/display-settings/  -> save ``{public_display: {...}, match_stats: {...}}``
Reading needs organizer access; saving needs the ``edit_settings`` capability.
"""
from rest_framework.response import Response

from apps.tournaments.services import competition_display, tournament_stats

from .base import TOCBaseView
from .cache_utils import bump_toc_scopes


def _payload(tournament):
    return {
        'public_display': competition_display.public_display(tournament),
        'match_stats': competition_display.stats_settings(tournament),
        'boards': tournament_stats.board_catalog(tournament),
        'football': tournament_stats.is_football(tournament),
        'battle_royale': tournament.format == 'battle_royale',
    }


class DisplaySettingsView(TOCBaseView):
    def get(self, request, slug):
        return Response(_payload(self.tournament))

    def post(self, request, slug):
        from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker
        if not StaffPermissionChecker(self.tournament, request.user).can_edit_settings():
            return Response({'error': 'You cannot change settings for this event.'}, status=403)
        data = request.data if isinstance(request.data, dict) else {}
        boards = (data.get('match_stats') or {}).get('boards') if isinstance(data.get('match_stats'), dict) else None
        if isinstance(boards, list):  # only boards this game knows
            known = {b['key'] for b in tournament_stats.board_catalog(self.tournament)}
            data['match_stats']['boards'] = [b for b in boards if b in known]
        competition_display.save(self.tournament, data)
        bump_toc_scopes(self.tournament.id, 'overview', 'matches')
        return Response(_payload(self.tournament))
