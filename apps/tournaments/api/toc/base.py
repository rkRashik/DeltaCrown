"""
TOC API — Base mixins for tournament lookup + permission checks.

All TOC API views inherit from TOCBaseView which:
1. Resolves the tournament from the URL slug
2. Checks organizer/staff permission
3. Injects self.tournament for subclasses
"""

import logging
import time

from django.core.cache import cache
from django.http import Http404
from rest_framework import status
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tournaments.models.tournament import Tournament
from apps.tournaments.services.lifecycle_service import TournamentLifecycleService


logger = logging.getLogger("toc.request")


# Which staff permission a change needs, by API module. Views can set their own with
# required_capabilities. The organizer and a head admin pass every check.
WRITE_CAPABILITIES = {
    'alerts': (),
    'announcements': ('make_announcements',),
    'notifications': ('make_announcements',),
    'brackets': ('manage_brackets',),
    'matches': ('manage_brackets', 'resolve_disputes'),
    'lobby': ('manage_brackets',),
    'checkin': ('manage_registrations', 'manage_brackets'),
    'disputes': ('resolve_disputes',),
    'participants_advanced': ('manage_registrations',),
    'rosters': ('manage_registrations',),
    'payments': ('approve_payments',),
    'streams': ('make_announcements', 'manage_media', 'edit_settings'),
    'prizes': ('edit_settings', 'approve_payments'),
    'rbac': ('manage_staff',),
}


class TOCBaseView(APIView):
    """
    Base class for all TOC API endpoints.

    URL pattern: /api/toc/<slug:slug>/...
    """

    permission_classes = [IsAuthenticated]
    required_capabilities = ()
    slow_request_ms = 250
    perf_counter_ttl_seconds = 60 * 90

    def get_tournament(self):
        slug = self.kwargs.get('slug')
        try:
            tournament = Tournament.objects.select_related('game', 'organizer').get(slug=slug)
            return tournament
        except Tournament.DoesNotExist:
            raise Http404(f'Tournament not found: {slug}')

    def check_toc_permission(self, tournament, user):
        """Verify user has organizer-level access to this tournament."""
        from apps.tournaments.services.staff_permission_checker import StaffPermissionChecker
        checker = StaffPermissionChecker(tournament, user)
        needed = self.required_capabilities
        if not needed and self.request.method not in SAFE_METHODS:
            needed = WRITE_CAPABILITIES.get(type(self).__module__.rsplit('.', 1)[-1], ('edit_settings',))
        return checker.can_access_organizer_hub() and (not needed or checker.has_any(needed))

    def initial(self, request, *args, **kwargs):
        self._toc_request_started_at = time.perf_counter()
        super().initial(request, *args, **kwargs)
        self.tournament = self.get_tournament()
        if not self.check_toc_permission(self.tournament, request.user):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('You do not have access to this tournament.')
        try:
            TournamentLifecycleService.auto_advance(self.tournament)
            self.tournament.refresh_from_db(fields=['status'])
        except Exception:
            pass


    def finalize_response(self, request, response, *args, **kwargs):
        finalized = super().finalize_response(request, response, *args, **kwargs)

        started_at = getattr(self, '_toc_request_started_at', None)
        if started_at is None:
            return finalized

        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
        finalized['X-TOC-Elapsed-MS'] = str(elapsed_ms)

        status_code = getattr(finalized, 'status_code', 0)
        tournament_id = getattr(getattr(self, 'tournament', None), 'id', None)
        should_log = elapsed_ms >= self.slow_request_ms or status_code >= 400
        if should_log:
            logger.info(
                "TOC request method=%s view=%s path=%s status=%s elapsed_ms=%s tournament_id=%s user_id=%s",
                getattr(request, 'method', 'UNKNOWN'),
                self.__class__.__name__,
                getattr(request, 'path', ''),
                status_code,
                elapsed_ms,
                tournament_id,
                getattr(getattr(request, 'user', None), 'id', None),
            )

        if tournament_id:
            minute_bucket = int(time.time() // 60)
            prefix = f"toc:perf:{tournament_id}:{minute_bucket}"
            self._increment_perf_counter(f"{prefix}:total")
            if elapsed_ms >= self.slow_request_ms:
                self._increment_perf_counter(f"{prefix}:slow")
            if status_code >= 400:
                self._increment_perf_counter(f"{prefix}:error")

        return finalized

    def _increment_perf_counter(self, key: str) -> None:
        """Cache-safe increment with fallback for backends that don't support atomic incr."""
        try:
            cache.incr(key)
            cache.touch(key, timeout=self.perf_counter_ttl_seconds)
            return
        except Exception:
            pass

        current = cache.get(key)
        if current is None:
            cache.set(key, 1, timeout=self.perf_counter_ttl_seconds)
            return

        try:
            cache.set(key, int(current) + 1, timeout=self.perf_counter_ttl_seconds)
        except Exception:
            # Best-effort metrics only; never fail request flow.
            pass
