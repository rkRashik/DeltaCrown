"""TOC lobbies: GET lobby/, POST lobby/config/. Room codes are shared through the match room's own endpoint."""

from rest_framework.response import Response

from apps.tournaments.api.toc.base import TOCBaseView
from apps.tournaments.api.toc.lobby_service import TOCLobbyService


class LobbyDashboardView(TOCBaseView):
    def get(self, request, slug):
        return Response(TOCLobbyService.get_lobby_dashboard(self.tournament))


class LobbyConfigView(TOCBaseView):
    def post(self, request, slug):
        return Response(TOCLobbyService.update_lobby_config(self.tournament, request.data))
