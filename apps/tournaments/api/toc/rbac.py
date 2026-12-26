"""
TOC Sprint 10 — RBAC API Views
==========================================
S10-B1  Staff role management
S10-B2  Permission checker
S10-B5  User search (for staff assignment)
"""

from rest_framework import status
from rest_framework.response import Response

from .base import TOCBaseView
from .rbac_service import TOCRBACService


# ------------------------------------------------------------------
# S10-B1  Staff roles
# ------------------------------------------------------------------
class StaffListView(TOCBaseView):
    """GET — list staff  |  POST — assign staff."""

    def get(self, request, slug):
        svc = TOCRBACService(self.tournament)
        return Response(svc.list_staff())

    def post(self, request, slug):
        svc = TOCRBACService(self.tournament)
        result = svc.assign_staff(
            request.data.get("user_id"),
            request.data.get("role_id"),
        )
        return Response(result, status=status.HTTP_201_CREATED)


class StaffDetailView(TOCBaseView):
    """DELETE — remove staff assignment."""

    def delete(self, request, slug, pk):
        svc = TOCRBACService(self.tournament)
        svc.remove_staff(pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class RoleListView(TOCBaseView):
    """GET — list available roles."""

    def get(self, request, slug):
        svc = TOCRBACService(self.tournament)
        return Response(svc.list_roles())


# ------------------------------------------------------------------
# S10-B5  User search (for assign-staff modal)
# ------------------------------------------------------------------
class UserSearchView(TOCBaseView):
    """GET ?q=<query>: find a player by part of the username, or by the exact email."""

    required_capabilities = ('manage_staff', 'manage_registrations')

    def get(self, request, slug):
        from django.contrib.auth import get_user_model
        from django.db.models import Q

        User = get_user_model()
        q = request.query_params.get("q", "").strip()
        if len(q) < 2:
            return Response([])

        users = (
            User.objects.filter(
                Q(username__icontains=q) | Q(email__iexact=q)
            )
            .exclude(is_active=False)
            .order_by("username")[:15]
        )
        return Response([
            {
                "id": u.pk,
                "username": u.username,
                "display_name": getattr(u, "display_name", u.username),
            }
            for u in users
        ])


# ------------------------------------------------------------------
# S10-B2  Permission checker
# ------------------------------------------------------------------
class PermissionsView(TOCBaseView):
    """GET — current user's permissions for this tournament."""

    def get(self, request, slug):
        svc = TOCRBACService(self.tournament)
        return Response(svc.get_user_permissions(request.user))
