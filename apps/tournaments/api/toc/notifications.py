"""TOC automatic messages: GET notifications/, POST notifications/email/, POST notifications/messages/<event>/."""

from rest_framework.response import Response

from apps.tournaments.api.toc.base import TOCBaseView
from apps.tournaments.api.toc.notifications_service import TOCNotificationsService


class NotificationsDashboardView(TOCBaseView):
    def get(self, request, slug):
        return Response(TOCNotificationsService.get_notifications_dashboard(self.tournament))


class NotificationsMessageView(TOCBaseView):
    def post(self, request, slug, event):
        return Response(TOCNotificationsService.save_message(self.tournament, event, request.data))


class NotificationsEmailView(TOCBaseView):
    def post(self, request, slug):
        return Response(TOCNotificationsService.save_email(self.tournament, request.data.get("enabled") is True))
