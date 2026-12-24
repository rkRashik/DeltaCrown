
from deltacrown.branding import brand_copy
import logging
import json
from urllib.parse import quote
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.urls import reverse
from django.apps import apps
from django.contrib import messages
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST
from .decorators import require_auth_json
from .selectors import get_feed_page, get_preview_payload
from .services import NotificationActionError, NotificationActionService
from .unread_cache import get_unread_count_for_user, invalidate_unread_count_for_user

logger = logging.getLogger(__name__)

Notification = apps.get_model("notifications", "Notification")
UserProfile = apps.get_model("user_profile", "UserProfile")


def _user(user):
    # Recipient FK now targets the custom accounts.User
    return user


def _safe_media_url(obj, field='avatar'):
    """Best-effort resolver for image field URLs."""
    try:
        media = getattr(obj, field, None)
        return media.url if media else ''
    except Exception:
        return ''


def _avatar_fallback(name: str, bg: str = '1f2937') -> str:
    """Stable fallback avatar URL for users/teams without uploaded images."""
    label = quote((name or brand_copy('[[brand]]'))[:40])
    return f'https://ui-avatars.com/api/?name={label}&background={bg}&color=fff&size=96&bold=true'


def _attach_notification_ui(items):
    """Attach dynamic UI metadata to notification model instances."""
    if not items:
        return

    icon_map = {
        'follow_request': 'fa-solid fa-user-clock',
        'follow_request_approved': 'fa-solid fa-user-check',
        'follow_request_rejected': 'fa-solid fa-user-minus',
        'invite_sent': 'fa-solid fa-user-plus',
        'invite_accepted': 'fa-solid fa-circle-check',
        'match_scheduled': 'fa-solid fa-calendar-check',
        'match_result': 'fa-solid fa-bolt',
        'achievement_earned': 'fa-solid fa-trophy',
        'payment_verified': 'fa-solid fa-wallet',
        'payout_received': 'fa-solid fa-coins',
        'join_request_received': 'fa-solid fa-user-group',
        'join_request_accepted': 'fa-solid fa-user-group',
        'ranking_changed': 'fa-solid fa-chart-line',
        'user_followed': 'fa-solid fa-user-check',
    }

    follow_request_ids = [
        n.action_object_id
        for n in items
        if n.type == 'follow_request' and n.action_object_id
    ]
    invite_ids = [
        n.action_object_id
        for n in items
        if n.type == 'invite_sent' and getattr(n, 'action_type', '') == 'team_invite' and n.action_object_id
    ]

    follow_meta = {}
    if follow_request_ids:
        try:
            FollowRequest = apps.get_model("user_profile", "FollowRequest")
            for req in FollowRequest.objects.filter(id__in=follow_request_ids).select_related('requester', 'requester__user'):
                requester_name = getattr(req.requester, 'display_name', '') or req.requester.user.username
                follow_meta[req.id] = {
                    'name': requester_name,
                    'avatar': _safe_media_url(req.requester, 'avatar') or _avatar_fallback(requester_name, '0f3460'),
                    'is_pending': req.status == FollowRequest.STATUS_PENDING,
                }
        except Exception as e:
            logger.warning("Failed to enrich follow-request notification UI: %s", e)

    invite_meta = {}
    if invite_ids:
        try:
            TeamInvite = apps.get_model("organizations", "TeamInvite")
            for inv in TeamInvite.objects.filter(id__in=invite_ids).select_related('team', 'inviter'):
                team_name = inv.team.name if inv.team else 'Team'
                invite_meta[inv.id] = {
                    'team_name': team_name,
                    'team_logo': _safe_media_url(inv.team, 'logo') or _avatar_fallback(team_name, '1e293b'),
                    'role': inv.role,
                    'inviter_name': inv.inviter.username if inv.inviter else '',
                    'is_pending': inv.status == 'PENDING' and (not inv.expires_at or inv.expires_at > timezone.now()),
                }
        except Exception as e:
            logger.warning("Failed to enrich team-invite notification UI: %s", e)

    for n in items:
        n.ui_icon = icon_map.get(n.type, 'fa-solid fa-bell')
        n.ui_avatar = ''
        n.ui_actor_name = ''
        n.ui_team_name = ''
        n.ui_role = ''
        n.ui_follow_request_id = None
        n.ui_invite_id = None
        n.ui_show_follow_actions = False
        n.ui_show_invite_actions = False

        if n.type == 'follow_request' and n.action_object_id:
            meta = follow_meta.get(n.action_object_id)
            if meta:
                n.ui_avatar = meta['avatar']
                n.ui_actor_name = meta['name']
                n.ui_follow_request_id = n.action_object_id
                n.ui_show_follow_actions = meta['is_pending']

        if n.type == 'invite_sent' and getattr(n, 'action_type', '') == 'team_invite' and n.action_object_id:
            meta = invite_meta.get(n.action_object_id)
            if meta:
                n.ui_avatar = meta['team_logo']
                n.ui_team_name = meta['team_name']
                n.ui_role = meta['role']
                n.ui_actor_name = meta['inviter_name']
                n.ui_invite_id = n.action_object_id
                n.ui_show_invite_actions = meta['is_pending']


def _build_invite_details(items):
    """Build invite metadata map for bell dropdown invite cards."""
    invite_ids = [
        n.action_object_id
        for n in items
        if n.type == 'invite_sent'
        and getattr(n, 'action_type', '') == 'team_invite'
        and n.action_object_id
    ]

    details = {}
    if not invite_ids:
        return details

    try:
        TeamInvite = apps.get_model("organizations", "TeamInvite")
        Game = apps.get_model("games", "Game")
        game_map = {g.id: g.name for g in Game.objects.all().only("id", "name")}

        invites = TeamInvite.objects.filter(id__in=invite_ids).select_related("team", "inviter")
        for inv in invites:
            team_name = inv.team.name if inv.team else 'Team'
            details[inv.id] = {
                "team_name": team_name,
                "team_slug": inv.team.slug if inv.team else "",
                "team_logo": _safe_media_url(inv.team, "logo") or _avatar_fallback(team_name, '1e293b'),
                "team_tag": getattr(inv.team, "tag", "") if inv.team else "",
                "game_name": game_map.get(getattr(inv.team, "game_id", None), "") if inv.team else "",
                "role": inv.role,
                "inviter": inv.inviter.username if inv.inviter else "Unknown",
                "status": inv.status,
            }
    except Exception as e:
        logger.warning("Failed to build invite_details for bell: %s", e)

    return details


@login_required
def list_view(request):
    u = _user(request.user)
    unread_count = get_unread_count_for_user(u)
    return render(request, "notifications/inbox.html", {"unread_count": unread_count})


@require_auth_json
def mark_all_read(request):
    """
    Mark all notifications as read for the current user.
    Phase 4 Step 1.1: Returns JSON instead of redirect for API usage.
    """
    u = _user(request.user)
    if request.method == "POST":
        updated_count = Notification.objects.filter(recipient=u, is_read=False).update(is_read=True)
        if updated_count:
            invalidate_unread_count_for_user(u)
        return JsonResponse({
            "success": True,
            "message": "All notifications marked as read.",
            "updated_count": updated_count
        })
    
    # GET request (legacy behavior)
    return JsonResponse({
        "success": False,
        "error": "method_not_allowed",
        "message": "Use POST to mark notifications as read"
    }, status=405)


@login_required
def mark_read(request, pk):
    u = _user(request.user)
    n = get_object_or_404(Notification, id=pk, recipient=u)
    was_unread = not getattr(n, "is_read", False)
    if request.method == "POST" and was_unread:
        n.is_read = True
        n.save(update_fields=["is_read"])
        invalidate_unread_count_for_user(u)
    
    # Return JSON for AJAX requests
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.content_type == 'application/json':
        return JsonResponse({
            "success": True,
            "message": "Notification marked as read." if was_unread else "Already read.",
            "notification_id": pk,
        })
    
    # Legacy: redirect for non-AJAX
    messages.success(request, "Notification marked as read.")
    next_url = request.POST.get("next") or request.META.get("HTTP_REFERER") or reverse("notifications:list")
    return redirect(next_url)


@login_required
def unread_count(request):
    u = _user(request.user)
    try:
        count = get_unread_count_for_user(u)
    except Exception:
        count = 0
    return JsonResponse({"count": count})


@require_auth_json
def nav_preview(request):
    """
    API endpoint for navigation bell dropdown.
    Returns recent notifications + follow request count.
    
    GET /notifications/api/nav-preview/
    Returns JSON:
    {
        "success": true,
        "unread_count": int,
        "pending_follow_requests": int,
        "items": [
            {
                "id": int,
                "type": str,
                "title": str,
                "message": str,
                "url": str,
                "created_at": ISO timestamp,
                "is_read": bool,
                "action_label": str (optional),
                "action_url": str (optional)
            }
        ]
    }
    """
    u = _user(request.user)
    
    try:
        items = get_preview_payload(u, limit=10)
        unread_count = get_unread_count_for_user(u)
        
        # Count pending follow requests
        pending_follow_requests = 0
        try:
            FollowRequest = apps.get_model("user_profile", "FollowRequest")
            user_profile = UserProfile.objects.filter(user=u).first()
            if user_profile:
                pending_follow_requests = FollowRequest.objects.filter(
                    target=user_profile,
                    status='PENDING'
                ).count()
        except Exception as e:
            logger.warning(f"Failed to fetch pending follow requests: {e}")
        
        html_rows = []
        for item in items:
            html_rows.append(
                "<div class='notification-dropdown-item p-4 border-b border-white/10'>"
                f"<div class='text-sm text-white font-semibold'>{item.get('title', 'Notification')}</div>"
                f"<div class='text-xs text-slate-400 mt-1'>{item.get('htmlText', '')}</div>"
                "</div>"
            )
        html = "".join(html_rows) if html_rows else "<div class='p-8 text-center text-slate-500 text-sm'>No new notifications</div>"
        
        return JsonResponse({
            "success": True,
            "unread_count": unread_count,
            "pending_follow_requests": pending_follow_requests,
            "items": items,
            "html": html,
        })
    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": str(e)
        }, status=500)


@require_auth_json
def api_feed(request):
    """Consolidated feed endpoint for the modern notifications page."""
    if request.method != "GET":
        return JsonResponse({"success": False, "error": "method_not_allowed"}, status=405)

    try:
        page = int(request.GET.get("page", 1))
    except (TypeError, ValueError):
        page = 1

    try:
        page_size = int(request.GET.get("page_size", 20))
    except (TypeError, ValueError):
        page_size = 20

    feed = get_feed_page(_user(request.user), page=page, page_size=page_size)
    return JsonResponse(
        {
            "success": True,
            "items": feed.items,
            "page": feed.page,
            "page_size": feed.page_size,
            "total": feed.total,
            "has_next": feed.has_next,
        }
    )


@require_auth_json
def api_preview(request):
    """Top-N payload endpoint for bell dropdown and mobile sheet previews."""
    if request.method != "GET":
        return JsonResponse({"success": False, "error": "method_not_allowed"}, status=405)

    try:
        limit = int(request.GET.get("limit", 8))
    except (TypeError, ValueError):
        limit = 8

    user = _user(request.user)
    items = get_preview_payload(user, limit=limit)
    unread_count = get_unread_count_for_user(user)
    return JsonResponse({"success": True, "items": items, "count": len(items), "unread_count": unread_count})


@require_POST
@require_auth_json
def api_mark_read(request):
    """
    Mark one or many notifications as read/unread.
    Request body supports {"id": int} or {"ids": [int, ...]} and optional {"read": bool}.
    """
    payload = {}
    if request.body:
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"success": False, "error": "invalid_json"}, status=400)

    ids = payload.get("ids")
    mark_all = bool(payload.get("mark_all", False))
    read_state = payload.get("read", True)
    if not isinstance(read_state, bool):
        read_state = True

    if ids is None:
        single_id = payload.get("id")
        ids = [single_id] if single_id is not None else []

    ids = [nid for nid in ids if isinstance(nid, int)]
    if not ids and not mark_all:
        return JsonResponse({"success": False, "error": "no_ids_provided"}, status=400)

    base_qs = Notification.objects.filter(recipient=_user(request.user))
    if not mark_all:
        base_qs = base_qs.filter(id__in=ids)

    updated = base_qs.update(
        is_read=read_state,
        read_at=timezone.now() if read_state else None,
    )
    if updated:
        invalidate_unread_count_for_user(_user(request.user))
    return JsonResponse({"success": True, "updated_count": updated, "read": read_state})


@require_POST
@require_auth_json
def api_toggle_read(request):
    """Toggle a single notification read/unread state."""
    payload = {}
    if request.body:
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"success": False, "error": "invalid_json"}, status=400)

    notification_id = payload.get("id")
    if not isinstance(notification_id, int):
        return JsonResponse({"success": False, "error": "invalid_notification_id"}, status=400)

    n = Notification.objects.filter(recipient=_user(request.user), id=notification_id).first()
    if not n:
        return JsonResponse({"success": False, "error": "not_found"}, status=404)

    new_state = not bool(n.is_read)
    n.is_read = new_state
    n.read_at = timezone.now() if new_state else None
    n.save(update_fields=["is_read", "read_at"])
    invalidate_unread_count_for_user(_user(request.user))
    return JsonResponse({"success": True, "id": notification_id, "read": new_state})


@require_POST
@require_auth_json
def api_delete(request):
    """Delete one or many notifications for current user."""
    payload = {}
    if request.body:
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"success": False, "error": "invalid_json"}, status=400)

    ids = payload.get("ids")
    if ids is None:
        single_id = payload.get("id")
        ids = [single_id] if single_id is not None else []

    ids = [nid for nid in ids if isinstance(nid, int)]
    if not ids:
        return JsonResponse({"success": False, "error": "no_ids_provided"}, status=400)

    deleted_count, _ = Notification.objects.filter(
        recipient=_user(request.user),
        id__in=ids,
    ).delete()
    if deleted_count:
        invalidate_unread_count_for_user(_user(request.user))
    return JsonResponse({"success": True, "deleted_count": deleted_count})


@require_POST
@require_auth_json
def api_clear(request):
    """Delete all notifications for current user."""
    deleted_count, _ = Notification.objects.filter(recipient=_user(request.user)).delete()
    if deleted_count:
        invalidate_unread_count_for_user(_user(request.user))
    return JsonResponse({"success": True, "deleted_count": deleted_count})


@require_POST
@require_auth_json
def api_action(request, action_id):
    """Execute actionable notification commands for follow requests and team invites."""
    actor = _user(request.user)
    logger.info(
        "notification_action_started user_id=%s action_id=%s",
        actor.id,
        action_id,
    )
    try:
        result = NotificationActionService.execute(actor, action_id)
    except NotificationActionError as exc:
        logger.info(
            "notification_action_rejected user_id=%s action_id=%s error_code=%s status=%s",
            actor.id,
            action_id,
            exc.error_code,
            exc.status_code,
        )
        return JsonResponse(
            {
                "success": False,
                "action_id": action_id,
                "error": str(exc),
                "error_code": exc.error_code,
            },
            status=exc.status_code,
        )
    except Exception:
        logger.exception(
            "notification_action_failed user_id=%s action_id=%s",
            actor.id,
            action_id,
        )
        return JsonResponse(
            {
                "success": False,
                "action_id": action_id,
                "error": "Action execution failed.",
                "error_code": "action_execution_failed",
            },
            status=500,
        )

    logger.info(
        "notification_action_succeeded user_id=%s action_id=%s consumed=%s",
        actor.id,
        action_id,
        result.get("consumed_notifications", 0),
    )
    invalidate_unread_count_for_user(actor)
    return JsonResponse(
        {
            "success": True,
            "action_id": action_id,
            "status": "processed",
            **result,
        }
    )


@require_POST
@login_required
def delete_notification(request, pk):
    """
    Delete a single notification.
    POST /notifications/<id>/delete/
    Returns JSON for AJAX calls or redirects for form submissions.
    """
    u = _user(request.user)
    n = get_object_or_404(Notification, id=pk, recipient=u)
    n.delete()
    invalidate_unread_count_for_user(u)
    
    # Check if AJAX request
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            "success": True,
            "message": "Notification deleted"
        })
    
    messages.success(request, "Notification deleted.")
    return redirect(request.META.get("HTTP_REFERER") or reverse("notifications:list"))


@require_POST
@login_required
def clear_all_notifications(request):
    """
    Delete all notifications for the current user.
    POST /notifications/clear-all/
    Returns JSON for AJAX calls.
    """
    u = _user(request.user)
    deleted_count = Notification.objects.filter(recipient=u).delete()[0]
    if deleted_count:
        invalidate_unread_count_for_user(u)
    
    # Check if AJAX request
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            "success": True,
            "message": f"Deleted {deleted_count} notifications",
            "deleted_count": deleted_count
        })
    
    messages.success(request, f"Deleted {deleted_count} notifications.")
    return redirect(reverse("notifications:list"))


@require_POST
@require_auth_json
def accept_follow_request_inline(request, request_id):
    """
    Accept a follow request directly from notification.
    POST /notifications/api/follow-request/<id>/accept/
    """
    try:
        FollowRequest = apps.get_model("user_profile", "FollowRequest")
        Follow = apps.get_model("user_profile", "Follow")
        
        user_profile = UserProfile.objects.filter(user=_user(request.user)).first()
        if not user_profile:
            return JsonResponse({"success": False, "error": "Profile not found"}, status=404)
        
        follow_request = get_object_or_404(FollowRequest, id=request_id, target=user_profile)
        
        if follow_request.status != 'PENDING':
            return JsonResponse({"success": False, "error": "Request already processed"}, status=400)
        
        # Accept the request
        follow_request.status = 'APPROVED'
        follow_request.save()
        
        # Create follow relationship
        Follow.objects.get_or_create(
            follower=follow_request.requester.user,
            following=user_profile.user
        )
        
        return JsonResponse({
            "success": True,
            "message": "Follow request accepted"
        })
    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": str(e)
        }, status=500)


@require_POST
@require_auth_json
def reject_follow_request_inline(request, request_id):
    """
    Reject a follow request directly from notification.
    POST /notifications/api/follow-request/<id>/reject/
    """
    try:
        FollowRequest = apps.get_model("user_profile", "FollowRequest")
        
        user_profile = UserProfile.objects.filter(user=_user(request.user)).first()
        if not user_profile:
            return JsonResponse({"success": False, "error": "Profile not found"}, status=404)
        
        follow_request = get_object_or_404(FollowRequest, id=request_id, target=user_profile)
        
        if follow_request.status != 'PENDING':
            return JsonResponse({"success": False, "error": "Request already processed"}, status=400)
        
        # Reject the request
        follow_request.status = 'REJECTED'
        follow_request.save()
        
        return JsonResponse({
            "success": True,
            "message": "Follow request rejected"
        })
    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": str(e)
        }, status=500)


# ---------------------------------------------------------------------------
# Team Invite Accept / Decline (from notification bell or dashboard)
# ---------------------------------------------------------------------------

@require_POST
@require_auth_json
def accept_team_invite_inline(request, invite_id):
    """
    Accept a team invite directly from notification bell or dashboard.
    POST /notifications/api/team-invite/<id>/accept/
    
    Creates a TeamMembership with ACTIVE status, marks invite as ACCEPTED,
    and notifies the team owner.
    """
    from django.db import transaction
    from django.utils import timezone as tz

    try:
        TeamInvite = apps.get_model("organizations", "TeamInvite")
        TeamMembership = apps.get_model("organizations", "TeamMembership")

        invite = get_object_or_404(TeamInvite, id=invite_id)

        # Security: only the invited user can accept
        user = _user(request.user)
        if invite.invited_user_id != user.pk:
            return JsonResponse({"success": False, "error": "Not authorized"}, status=403)

        if invite.status != "PENDING":
            return JsonResponse({"success": False, "error": "Invite is no longer pending."}, status=400)

        if invite.expires_at and invite.expires_at < tz.now():
            invite.status = "EXPIRED"
            invite.save(update_fields=["status"])
            return JsonResponse({"success": False, "error": "This invite has expired."}, status=400)

        # Pre-flight: check if user already has an active independent team
        # for this game (prevents constraint violation with clear message)
        team = invite.team
        if not team.organization_id:
            existing = TeamMembership.objects.filter(
                user=user,
                game_id=team.game_id,
                organization_id__isnull=True,
                status="ACTIVE",
            ).exclude(team=team).first()
            if existing:
                return JsonResponse({
                    "success": False,
                    "error": (
                        f"You already have an active independent team "
                        f"for this game ({existing.team.name}). "
                        f"Leave that team first before accepting."
                    ),
                }, status=409)

        from apps.organizations.services.roster_capacity import roster_locked_message
        locked = roster_locked_message(team, user)
        if locked:
            return JsonResponse({"success": False, "error": locked}, status=400)

        with transaction.atomic():
            # Mark invite accepted
            invite.status = "ACCEPTED"
            invite.responded_at = tz.now()
            invite.save(update_fields=["status", "responded_at"])

            # Create membership (or reactivate if previously removed)
            # CRITICAL: must set game_id & organization_id for constraint enforcement
            membership, created = TeamMembership.objects.get_or_create(
                team=team,
                user=user,
                defaults={
                    "role": invite.role,
                    "status": "ACTIVE",
                    "game_id": team.game_id,
                    "organization_id": team.organization_id,
                },
            )
            if not created:
                membership.role = invite.role
                membership.status = "ACTIVE"
                membership.game_id = team.game_id
                membership.organization_id = team.organization_id
                membership.save(update_fields=["role", "status", "game_id", "organization_id"])

            # Mark the related notification as read
            Notification.objects.filter(
                recipient=user,
                action_object_id=invite_id,
                action_type="team_invite",
                is_read=False,
            ).update(is_read=True)
            invalidate_unread_count_for_user(user)

        # Notify team owner
        try:
            from apps.notifications.services import NotificationService
            NotificationService._send_notification_multi_channel(
                users=[team.created_by] if team.created_by else [],
                notification_type="invite_accepted",
                title=f"{user.username} joined your team!",
                body=f"{user.username} accepted the invite to join {team.name} as {invite.role}.",
                url=f"/teams/{team.slug}/",
            )
        except Exception as e:
            logger.warning(f"Failed to send invite-accepted notification: {e}")

        return JsonResponse({
            "success": True,
            "message": f"You joined {team.name}!",
            "team_slug": team.slug,
            "team_name": team.name,
        })

    except Exception as e:
        logger.error(f"Error accepting team invite {invite_id}: {e}", exc_info=True)
        return JsonResponse({"success": False, "error": "An unexpected error occurred"}, status=500)


@require_POST
@require_auth_json
def decline_team_invite_inline(request, invite_id):
    """
    Decline a team invite directly from notification bell or dashboard.
    POST /notifications/api/team-invite/<id>/decline/
    """
    from django.utils import timezone as tz

    try:
        TeamInvite = apps.get_model("organizations", "TeamInvite")

        invite = get_object_or_404(TeamInvite, id=invite_id)

        user = _user(request.user)
        if invite.invited_user_id != user.pk:
            return JsonResponse({"success": False, "error": "Not authorized"}, status=403)

        if invite.status != "PENDING":
            return JsonResponse({"success": False, "error": "Invite is no longer pending."}, status=400)

        invite.status = "DECLINED"
        invite.responded_at = tz.now()
        invite.save(update_fields=["status", "responded_at"])

        # Mark the related notification as read
        Notification.objects.filter(
            recipient=user,
            action_object_id=invite_id,
            action_type="team_invite",
            is_read=False,
        ).update(is_read=True)
        invalidate_unread_count_for_user(user)

        return JsonResponse({
            "success": True,
            "message": "Invite declined.",
        })

    except Exception as e:
        logger.error(f"Error declining team invite {invite_id}: {e}", exc_info=True)
        return JsonResponse({"success": False, "error": "An unexpected error occurred"}, status=500)
