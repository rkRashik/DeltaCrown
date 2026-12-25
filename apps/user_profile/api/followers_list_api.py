"""
Followers/Following API V2 - Modern Implementation
==================================================

Clean, professional API for followers/following lists.
Server-side rendering ready, optimized for performance.

Author: GitHub Copilot
Date: January 22, 2026
"""

import logging
import hashlib
from urllib.parse import quote
from django.http import JsonResponse
from deltacrown.branding import BRAND
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator, EmptyPage
from django.db.models import Q, Exists, OuterRef
from django.views.decorators.cache import cache_control, never_cache

from apps.user_profile.api.follow_lists_api import can_view_follow_list

from apps.user_profile.models_main import Follow, UserProfile

logger = logging.getLogger(__name__)

User = get_user_model()


def _build_initials(label: str, fallback: str = 'DC') -> str:
    value = (label or '').strip()
    if not value:
        return fallback

    parts = [chunk for chunk in value.split() if chunk]
    if len(parts) >= 2:
        initials = (parts[0][0] + parts[1][0]).upper()
    else:
        compact = ''.join(ch for ch in value if ch.isalnum())
        initials = (compact[:2] or value[:2] or fallback).upper()

    return ''.join(ch for ch in initials if ch.isalnum())[:2] or fallback


def _avatar_bg_color(seed: str) -> str:
    palette = ['#6B5428', '#3A4A5C', '#4A3A5C', '#2F4F46', '#5C3A3A', '#3F3F3F']
    digest = hashlib.sha256((seed or 'deltacrown').encode('utf-8')).hexdigest()
    return palette[int(digest[:2], 16) % len(palette)]


def _fallback_avatar_data_uri(display_name: str, username: str = '') -> str:
    label = display_name or username or BRAND['name']
    initials = _build_initials(label, fallback='DC')
    bg = _avatar_bg_color(username or label)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">'
        f'<rect width="96" height="96" fill="{bg}"/>'
        f'<text x="50%" y="53%" text-anchor="middle" dominant-baseline="middle" '
        'fill="#F6F1E7" font-family="Arial, sans-serif" font-size="34" font-weight="700">'
        f'{initials}</text>'
        '</svg>'
    )
    return f'data:image/svg+xml;utf8,{quote(svg)}'


def _safe_avatar_url(user, profile) -> str:
    avatar_url = profile.get_avatar_url() if profile else None
    if avatar_url:
        return avatar_url

    display_name = ''
    if profile:
        display_name = getattr(profile, 'display_name', '') or ''
    if not display_name:
        display_name = user.get_full_name() or user.username
    return _fallback_avatar_data_uri(display_name, user.username)


def _follow_list(request, username, list_type):
    """Followers or following of `username`, paginated, with the viewer's relationship to each person.

    list_type 'followers': rows are people following the target; 'following': people the target follows.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'success': False, 'error': 'Sign in to see this list.'}, status=401)
    try:
        target_user = User.objects.select_related('profile').get(username=username)
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'error': f'User @{username} not found'}, status=404)
    try:
        page = int(request.GET.get('page', 1))
        per_page = max(1, min(int(request.GET.get('per_page', 20)), 100))
    except ValueError:
        return JsonResponse({'success': False, 'error': 'Invalid page or per_page parameter'}, status=400)
    search_query = request.GET.get('search', '').strip()
    viewer = request.user

    # Private accounts and list visibility were ignored here: anyone signed in could read any list.
    profile = getattr(target_user, 'profile', None)
    privacy = getattr(profile, 'privacy_settings', None) if profile else None
    can_view, error_msg, status_code = can_view_follow_list(viewer, target_user, profile, privacy, list_type)
    if not can_view:
        return JsonResponse({'success': False, 'error': error_msg}, status=status_code)

    other = 'follower' if list_type == 'followers' else 'following'
    rows = Follow.objects.filter(**{('following' if list_type == 'followers' else 'follower'): target_user})
    if search_query:
        rows = rows.filter(
            Q(**{f'{other}__username__icontains': search_query})
            | Q(**{f'{other}__profile__display_name__icontains': search_query})
        )
    # Both relationship flags in the same query (was two extra queries per row).
    rows = rows.select_related(f'{other}__profile').annotate(
        is_followed_by_viewer=Exists(Follow.objects.filter(follower=viewer, following=OuterRef(other))),
        follows_viewer=Exists(Follow.objects.filter(follower=OuterRef(other), following=viewer)),
    ).order_by('-created_at')

    paginator = Paginator(rows, per_page)
    try:
        page_obj = paginator.page(page)
    except EmptyPage:
        page_obj = paginator.page(paginator.num_pages)

    users_data = []
    for follow in page_obj:
        person = getattr(follow, other)
        person_profile = getattr(person, 'profile', None)
        is_self = person.id == viewer.id
        users_data.append({
            'id': person.id,
            'username': person.username,
            'display_name': (person_profile.display_name if person_profile else '') or person.get_full_name() or person.username,
            'avatar_url': _safe_avatar_url(person, person_profile),
            'bio': person_profile.bio[:100] if person_profile and person_profile.bio else None,
            'verified': person_profile.kyc_status == 'verified' if person_profile else False,
            'is_following': follow.is_followed_by_viewer,
            # On your own followers list everyone follows you; the tag only means something elsewhere.
            'follows_you': follow.follows_viewer and not is_self and not (list_type == 'followers' and target_user.id == viewer.id),
            'is_mutual': follow.is_followed_by_viewer and follow.follows_viewer and not is_self,
            'is_self': is_self,
            'profile_url': f'/@{person.username}/',
            'followed_at': follow.created_at.isoformat(),
        })

    pagination = {
        'page': page_obj.number,
        'per_page': per_page,
        'total': paginator.count,
        'total_pages': paginator.num_pages,
        'has_next': page_obj.has_next(),
        'has_previous': page_obj.has_previous(),
    }
    return JsonResponse({
        'success': True,
        list_type: users_data,
        'users': users_data,
        'pagination': pagination,
        'data': {'users': users_data, 'pagination': pagination},
        'meta': {'target_user': username, 'search_query': search_query or None, 'viewer': viewer.username},
    })


@never_cache  # follow buttons change state; a cached list showed old "Follow"/"Following" after a click
def get_followers_list(request, username):
    """GET /api/profile/<username>/followers/?page=&per_page=&search="""
    return _follow_list(request, username, 'followers')


@never_cache
def get_following_list(request, username):
    """GET /api/profile/<username>/following/?page=&per_page=&search="""
    return _follow_list(request, username, 'following')


@login_required
@cache_control(max_age=300, private=True)  # Cache for 5 minutes
def get_mutual_followers(request, username):
    """
    Get users who follow both the viewer and the target user.
    
    Query Parameters:
        - limit: Max results (default: 10, max: 50)
    
    Response: Simplified user list
    """
    try:
        target_user = User.objects.get(username=username)
        viewer = request.user
        
        if viewer == target_user:
            return JsonResponse({
                'success': True,
                'data': {'users': []},
                'meta': {'message': 'Cannot get mutual followers with yourself'}
            })
        
        limit = min(int(request.GET.get('limit', 10)), 50)
        
        # Get users who follow both viewer and target
        mutual_followers = Follow.objects.filter(
            following=target_user
        ).filter(
            follower__in=Follow.objects.filter(
                following=viewer
            ).values_list('follower', flat=True)
        ).select_related('follower__profile')[:limit]
        
        users_data = []
        for follow in mutual_followers:
            follower = follow.follower
            profile = getattr(follower, 'profile', None)
            
            users_data.append({
                'id': follower.id,
                'username': follower.username,
                'display_name': profile.display_name if profile else follower.username,
                'avatar_url': _safe_avatar_url(follower, profile),
                'profile_url': f'/@{follower.username}/'
            })
        
        return JsonResponse({
            'success': True,
            'data': {
                'users': users_data,
                'count': len(users_data)
            },
            'meta': {
                'target_user': username,
                'viewer': viewer.username
            }
        })
        
    except User.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': f'User @{username} not found'
        }, status=404)
    
    except Exception as e:
        logger.exception(f"Error in get_mutual_followers_api_v2 for {username}: {str(e)}")
        return JsonResponse({
            'success': False,
            'error': 'Server error',
            'detail': str(e) if request.user.is_staff else None
        }, status=500)
