"""
Team Invite Service - Phase D

Handles invite listing, acceptance, and decline operations for:
1. TeamMembership invites (status=INVITED)
2. TeamInvite records (email-based invites)
"""

import logging
from typing import Dict, List, Any, Optional
from django.db import transaction
from django.db.models import Q
from django.contrib.auth import get_user_model
from django.utils import timezone
from dataclasses import dataclass

from apps.organizations.models import Team, TeamMembership, TeamInvite, TeamMembershipEvent
from apps.organizations.choices import MembershipEventType, MembershipRole, MembershipStatus, RosterSlot, TeamStatus
from apps.organizations.services.roster_capacity import roster_full_message, roster_locked_message

User = get_user_model()
logger = logging.getLogger(__name__)


# ============================================================================
# DTOs
# ============================================================================

@dataclass
class MembershipInviteDTO:
    """Represents a TeamMembership invite."""
    id: int
    team_id: int
    team_name: str
    team_slug: str
    team_logo: Optional[str]
    game_name: str
    game_icon: Optional[str]
    role: str
    inviter_name: Optional[str]
    created_at: str
    status: str


@dataclass
class EmailInviteDTO:
    """Represents a TeamInvite (email-based)."""
    token: str
    team_id: int
    team_name: str
    team_slug: str
    team_logo: Optional[str]
    game_name: str
    game_icon: Optional[str]
    role: str
    invited_email: str
    inviter_name: Optional[str]
    created_at: str
    expires_at: Optional[str]
    status: str


@dataclass
class InvitesListDTO:
    """Combined list of all invites for a user."""
    membership_invites: List[MembershipInviteDTO]
    email_invites: List[EmailInviteDTO]
    total_count: int


# ============================================================================
# Service Errors
# ============================================================================

class InviteServiceError(Exception):
    """Base exception for invite service errors."""
    def __init__(self, error_code: str, message: str, safe_message: str):
        self.error_code = error_code
        self.message = message
        self.safe_message = safe_message
        super().__init__(message)


class InviteNotFoundError(InviteServiceError):
    """Invite does not exist."""
    def __init__(self, message: str = "Invite not found"):
        super().__init__(
            error_code="INVITE_NOT_FOUND",
            message=message,
            safe_message="This invitation could not be found."
        )


class InviteExpiredError(InviteServiceError):
    """Invite has expired."""
    def __init__(self):
        super().__init__(
            error_code="INVITE_EXPIRED",
            message="Invite has expired",
            safe_message="This invitation has expired. Ask the team owner or manager to send you a new invitation."
        )


class InviteForbiddenError(InviteServiceError):
    """User not authorized to accept/decline this invite."""
    def __init__(self, safe_message: str = "You are not authorized to respond to this invitation."):
        super().__init__(
            error_code="INVITE_FORBIDDEN",
            message="User not authorized for this invite",
            safe_message=safe_message
        )


class InviteAlreadyAcceptedError(InviteServiceError):
    """Invite already accepted (idempotent safe)."""
    def __init__(self):
        super().__init__(
            error_code="INVITE_ALREADY_ACCEPTED",
            message="Invite already accepted",
            safe_message="This invitation has already been accepted."
        )


class InviteConflictError(InviteServiceError):
    """Accepting the invite would violate team membership product rules."""
    def __init__(self, conflicting_team_name: str):
        super().__init__(
            error_code="GAME_TEAM_CONFLICT",
            message=f"User already has an active team for this game: {conflicting_team_name}",
            safe_message=(
                "You already have an active team for this game "
                f"({conflicting_team_name}). Leave that team first to accept this invitation."
            )
        )
        self.team_name = conflicting_team_name


class InviteRosterFullError(InviteConflictError):
    """The team has no room left for another player. A conflict subclass, so existing handlers return a 400."""
    def __init__(self, message: str):
        InviteServiceError.__init__(self, error_code="ROSTER_FULL", message=message, safe_message=message)


def _assert_no_active_game_membership(user, team):
    conflicting_membership = (
        TeamMembership.objects
        .filter(
            user=user,
            game_id=team.game_id,
            status=MembershipStatus.ACTIVE,
            team__status=TeamStatus.ACTIVE,
        )
        .exclude(team=team)
        .select_related('team')
        .first()
    )
    if conflicting_membership:
        raise InviteConflictError(conflicting_membership.team.name)


# ============================================================================
# Joining a team (the one door: invitations, links, join requests and offers all end here)
# ============================================================================

def team_admins(team, *, exclude=None):
    """Everyone who runs this team: its owner and managers, and the organization's CEO and managers."""
    who = Q(pk=team.created_by_id) | Q(
        team_memberships__team=team, team_memberships__status=MembershipStatus.ACTIVE,
        team_memberships__role__in=(MembershipRole.OWNER, MembershipRole.MANAGER))
    if team.organization_id:
        who |= Q(pk=team.organization.ceo_id) | Q(
            organization_memberships__organization_id=team.organization_id,
            organization_memberships__role__in=('CEO', 'MANAGER'))
    return User.objects.filter(who, is_active=True).exclude(pk=getattr(exclude, 'pk', None)).distinct()


def notify_team(users, *, type, title, body, url, action_label, action_type='', action_object_id=None):
    """Team notices for these people. A failed notice never undoes the change it is about."""
    from apps.notifications.models import Notification
    try:
        with transaction.atomic():
            for user in users:
                Notification.objects.create(
                    recipient=user, type=type, title=title[:140], body=body, url=url, action_label=action_label, action_url=url,
                    category='team', action_type=action_type, action_object_id=action_object_id)
    except Exception:
        logger.exception('Team notification failed: %s', title)


def _slot_for(team, role):
    """Where a new member stands: players start while there is room in the lineup, then wait as substitutes."""
    if role in (MembershipRole.COACH, MembershipRole.ANALYST, MembershipRole.SUBSTITUTE):
        return role
    if role != MembershipRole.PLAYER:
        return None
    from apps.games.models.roster_config import GameRosterConfig
    size = GameRosterConfig.objects.filter(game_id=team.game_id).values_list('max_team_size', flat=True).first()
    starters = team.vnext_memberships.filter(status=MembershipStatus.ACTIVE, roster_slot=RosterSlot.STARTER).count()
    return RosterSlot.STARTER if size is None or starters < size else RosterSlot.SUBSTITUTE


@transaction.atomic
def join_team(team, user, *, role=MembershipRole.PLAYER, actor=None, source=''):
    """Put `user` on `team` and return the membership, or raise an InviteServiceError that says why not.

    `actor` is who let them in (a manager answering a request); without one the player joined by themselves.
    """
    actor = actor or user
    team = Team.objects.select_for_update(of=('self',)).select_related('organization').get(pk=team.pk)  # two people cannot take the last spot
    if team.status != TeamStatus.ACTIVE:
        raise InviteNotFoundError("The team is no longer active")
    rows = {m.status: m for m in team.vnext_memberships.filter(user=user).order_by('joined_at', 'id')}
    if MembershipStatus.ACTIVE in rows:
        raise InviteAlreadyAcceptedError()
    if MembershipStatus.SUSPENDED in rows:  # only the team can lift a suspension, never an invitation or a link
        raise InviteForbiddenError("This player is suspended from the team. A manager can lift that in the roster.")
    _assert_no_active_game_membership(user, team)
    refused = roster_locked_message(team, actor) or roster_full_message(team, role)
    if refused:
        raise InviteRosterFullError(refused)

    membership = rows.get(MembershipStatus.INVITED) or rows.get(MembershipStatus.INACTIVE) or TeamMembership(team=team, user=user)
    returning = bool(membership.pk)
    membership.status, membership.role, membership.roster_slot = MembershipStatus.ACTIVE, role, _slot_for(team, role)
    membership.left_at, membership.left_reason, membership.is_tournament_captain = None, '', False
    membership.save()
    if returning:
        TeamMembership.objects.filter(pk=membership.pk).update(joined_at=timezone.now())
    TeamMembershipEvent.objects.create(
        membership=membership, team=team, user=user, actor=actor, event_type=MembershipEventType.JOINED,
        new_role=role, new_status=MembershipStatus.ACTIVE, metadata={'source': source})

    # Whatever else was open between this player and this team is settled now.
    now = timezone.now()
    _paired_invites(user).filter(team=team, status='PENDING').update(status='ACCEPTED', responded_at=now)
    from apps.organizations.models.join_request import TeamJoinRequest
    TeamJoinRequest.objects.filter(team=team, user=user, status__in=TeamJoinRequest.OPEN).update(
        status='ACCEPTED', reviewed_at=now, updated_at=now)

    from apps.organizations.services.hub_cache import invalidate_hub_cache
    from apps.organizations.services.profile_sync import sync_primary_team
    invalidate_hub_cache(game_id=team.game_id)
    sync_primary_team(user)
    if actor == user:
        notify_team(team_admins(team, exclude=user), type='roster_changed', title=f'@{user.username} joined {team.name}',
                    body=f'@{user.username} is on the roster now.', url=f'/teams/{team.slug}/manage/#roster', action_label='Open roster')
    return membership


# ============================================================================
# Invitation validity (the one rule every acceptance path uses)
# ============================================================================

def _paired_invites(user):
    """The TeamInvite rows issued to this user (by account, or by e-mail before sign-up), newest first."""
    match = Q(invited_user=user)
    if user.email:
        match |= Q(invited_user__isnull=True, invited_email__iexact=user.email)
    return TeamInvite.objects.filter(match).order_by('-created_at', '-id')


def _invite_state(pairs) -> str:
    """'open', 'expired' or 'revoked' for an invited membership, from its paired invites (newest first).

    No paired invite at all means a legacy invitation that never had an expiry: it stays open. Expired pairs that are
    still PENDING are marked EXPIRED, so sender and recipient see the same status.
    """
    if not pairs:
        return 'open'
    now = timezone.now()
    lapsed = [p for p in pairs if p.status == 'PENDING' and p.expires_at <= now]
    for pair in lapsed:
        pair.status = 'EXPIRED'
        pair.save(update_fields=['status'])
    if any(p.status == 'PENDING' for p in pairs):
        return 'open'
    return 'expired' if pairs[0].status == 'EXPIRED' else 'revoked'


def _close_invites(pairs, status: str) -> None:
    for pair in pairs:
        if pair.status == 'PENDING':
            pair.status = status
            pair.responded_at = timezone.now()
            pair.save(update_fields=['status', 'responded_at'])


# ============================================================================
# Team Invite Service
# ============================================================================

class TeamInviteService:
    """Service for managing team invitations."""

    @staticmethod
    def _image_url(obj, field: str = 'logo') -> Optional[str]:
        """Safely extract image URL from a model field."""
        try:
            image = getattr(obj, field, None)
            return image.url if image else None
        except Exception:
            return None
    
    @staticmethod
    def list_user_invites(user_id: int) -> InvitesListDTO:
        """
        List all pending invites for a user.
        
        Returns both:
        1. TeamMembership records with status=INVITED
        2. TeamInvite records matching user's email with status=PENDING
        
        Args:
            user_id: User ID to fetch invites for
            
        Returns:
            InvitesListDTO with membership_invites and email_invites
            
        Query Budget: ≤5 queries (optimized with prefetch_related)
        """
        from apps.games.models import Game

        user = User.objects.get(id=user_id)
        
        # 1. Membership invites (status=INVITED)
        membership_invites_qs = TeamMembership.objects.filter(
            user=user,
            status=MembershipStatus.INVITED
        ).select_related(
            'team',
            'team__organization'
        )
        
        # 2. Email invites (status=PENDING, matching user email)
        email_invites_qs = TeamInvite.objects.filter(
            invited_email__iexact=user.email or 'no address',  # an account without an address never matches a blank one
            status='PENDING'
        ).select_related(
            'team',
            'inviter'
        )
        
        # Prefetch all games in ONE query
        all_team_ids = []
        all_team_ids.extend(m.team_id for m in membership_invites_qs)
        all_team_ids.extend(e.team_id for e in email_invites_qs)
        
        # Build game lookups in two compact queries.
        game_lookup = {}
        game_icon_lookup = {}
        if all_team_ids:
            teams_with_games = Team.objects.filter(
                id__in=all_team_ids
            ).only('id', 'game_id')

            game_ids = set()
            for team in teams_with_games:
                if team.game_id:
                    game_ids.add(team.game_id)
                    game_lookup[team.id] = "Unknown Game"
                else:
                    game_lookup[team.id] = "Unknown Game"

            if game_ids:
                games = Game.objects.filter(id__in=game_ids).only('id', 'name', 'icon')
                game_map = {g.id: g for g in games}
                for team in teams_with_games:
                    game = game_map.get(team.game_id)
                    if game:
                        game_lookup[team.id] = game.name
                        game_icon_lookup[team.id] = TeamInviteService._image_url(game, 'icon')
        
        # Convert membership invites
        membership_invites = []
        pairs_by_team = {}
        for pair in _paired_invites(user).filter(team_id__in=[m.team_id for m in membership_invites_qs]):
            pairs_by_team.setdefault(pair.team_id, []).append(pair)
        for invite in membership_invites_qs:
            state = _invite_state(pairs_by_team.get(invite.team_id, []))
            if state == 'revoked' or invite.team.status != TeamStatus.ACTIVE:
                continue
            game_name = game_lookup.get(invite.team_id, "Unknown Game")
            
            # Get inviter name (team creator or org name)
            inviter_name = None
            if invite.team.created_by:
                inviter_name = invite.team.created_by.username
            elif invite.team.organization:
                inviter_name = f"{invite.team.organization.name} (Org)"
            
            membership_invites.append(MembershipInviteDTO(
                id=invite.id,
                team_id=invite.team.id,
                team_name=invite.team.name,
                team_slug=invite.team.slug,
                team_logo=TeamInviteService._image_url(invite.team, 'logo'),
                game_name=game_name,
                game_icon=game_icon_lookup.get(invite.team_id),
                role=invite.role,
                inviter_name=inviter_name,
                created_at=invite.joined_at.isoformat() if invite.joined_at else timezone.now().isoformat(),
                status='EXPIRED' if state == 'expired' else invite.status
            ))
        
        # Convert email invites (filter expired)
        email_invites = []
        for invite in email_invites_qs:
            # Mark expired if needed
            if invite.is_expired():
                invite.mark_expired_if_needed()
                continue  # Skip expired invites
            
            game_name = game_lookup.get(invite.team_id, "Unknown Game")
            inviter_name = invite.inviter.username if invite.inviter else None
            
            email_invites.append(EmailInviteDTO(
                token=str(invite.token),
                team_id=invite.team.id,
                team_name=invite.team.name,
                team_slug=invite.team.slug,
                team_logo=TeamInviteService._image_url(invite.team, 'logo'),
                game_name=game_name,
                game_icon=game_icon_lookup.get(invite.team_id),
                role=invite.role,
                invited_email=invite.invited_email,
                inviter_name=inviter_name,
                created_at=invite.created_at.isoformat(),
                expires_at=invite.expires_at.isoformat() if invite.expires_at else None,
                status=invite.status
            ))
        
        return InvitesListDTO(
            membership_invites=membership_invites,
            email_invites=email_invites,
            total_count=len(membership_invites) + len(email_invites)
        )
    
    @staticmethod
    def accept_membership_invite(membership_id: int, actor_user_id: int) -> Dict[str, Any]:
        """
        Accept a TeamMembership invite.
        
        Changes status from INVITED → ACTIVE.
        
        Args:
            membership_id: TeamMembership ID
            actor_user_id: User accepting the invite
            
        Returns:
            Dict with team_id, team_slug, team_url
            
        Raises:
            InviteNotFoundError: Membership doesn't exist
            InviteForbiddenError: User not authorized
            InviteAlreadyAcceptedError: Already accepted (idempotent)
            InviteExpiredError: The paired invitation ran out
        """
        with transaction.atomic():
            result = TeamInviteService._activate_membership(membership_id, actor_user_id)
        if result is None:  # raised outside the transaction so the EXPIRED mark is kept
            raise InviteExpiredError()
        return result

    @staticmethod
    def _activate_membership(membership_id: int, actor_user_id: int) -> Optional[Dict[str, Any]]:
        owner = TeamMembership.objects.filter(id=membership_id).select_related('user').first()
        if owner is None:
            raise InviteNotFoundError("Membership invite not found")

        # Security check: only invited user can accept
        if owner.user_id != actor_user_id:
            raise InviteForbiddenError()

        # Lock order everywhere: invites, then the membership (cancel_invite takes the same order).
        pairs = list(_paired_invites(owner.user).filter(team_id=owner.team_id).select_for_update())
        try:
            membership = TeamMembership.objects.select_for_update().select_related('team').get(
                id=membership_id
            )
        except TeamMembership.DoesNotExist:
            raise InviteNotFoundError("Membership invite not found")
        
        # Idempotent: if already ACTIVE, return success
        if membership.status == MembershipStatus.ACTIVE:
            raise InviteAlreadyAcceptedError()
        
        # Must be INVITED status
        if membership.status != MembershipStatus.INVITED:
            raise InviteNotFoundError("Invite is not in pending state")

        if membership.team.status != TeamStatus.ACTIVE:
            raise InviteNotFoundError("The team is no longer active")

        state = _invite_state(pairs)
        if state == 'expired':
            return None
        if state == 'revoked':
            raise InviteNotFoundError("Invite was withdrawn")

        membership = join_team(membership.team, membership.user, role=membership.role, source='invite')
        return TeamInviteService._joined(membership)

    @staticmethod
    def _joined(membership) -> Dict[str, Any]:
        team = membership.team
        return {
            'team_id': team.id,
            'team_slug': team.slug,
            'team_name': team.name,
            'team_url': team.get_absolute_url(),
            'role': membership.role,
        }

    @staticmethod
    @transaction.atomic
    def decline_membership_invite(membership_id: int, actor_user_id: int) -> Dict[str, Any]:
        """
        Decline a TeamMembership invite.
        
        Changes status from INVITED → DECLINED (soft delete).
        
        Args:
            membership_id: TeamMembership ID
            actor_user_id: User declining the invite
            
        Returns:
            Dict with success=True
            
        Raises:
            InviteNotFoundError: Membership doesn't exist
            InviteForbiddenError: User not authorized
            
        Query Budget: ≤6 queries
        """
        owner = TeamMembership.objects.filter(id=membership_id, user_id=actor_user_id).select_related('user').first()
        pairs = list(_paired_invites(owner.user).filter(team_id=owner.team_id).select_for_update()) if owner else []

        # Lock row
        try:
            membership = TeamMembership.objects.select_for_update().get(id=membership_id)
        except TeamMembership.DoesNotExist:
            raise InviteNotFoundError("Membership invite not found")
        
        # Security check
        if membership.user_id != actor_user_id:
            raise InviteForbiddenError()
        
        # Must be INVITED status
        if membership.status != MembershipStatus.INVITED:
            raise InviteNotFoundError("Invite is not in pending state")
        
        # Decline: soft delete by changing status
        old_status = membership.status
        membership.status = MembershipStatus.INACTIVE
        membership.save(update_fields=['status'])
        _invite_state(pairs)  # anything already lapsed is recorded as EXPIRED, not DECLINED
        _close_invites(pairs, 'DECLINED')

        TeamMembershipEvent.objects.create(
            membership=membership,
            team=membership.team,
            user=membership.user,
            actor=membership.user,
            event_type=MembershipEventType.STATUS_CHANGED,
            old_status=old_status,
            new_status=MembershipStatus.INACTIVE,
            metadata={'reason': 'invite_declined'},
        )
        
        return {'success': True}
    
    @staticmethod
    def accept_email_invite(token: str, actor_user_id: int) -> Dict[str, Any]:
        """
        Accept an email-based TeamInvite.
        
        Creates TeamMembership with ACTIVE status and marks invite ACCEPTED.
        
        Args:
            token: UUID token from TeamInvite
            actor_user_id: User accepting the invite
            
        Returns:
            Dict with team_id, team_slug, team_url
            
        Raises:
            InviteNotFoundError: Token invalid
            InviteExpiredError: Invite expired
            InviteForbiddenError: Email doesn't match
            InviteAlreadyAcceptedError: Already accepted
        """
        with transaction.atomic():
            result = TeamInviteService._activate_from_token(token, actor_user_id)
        if result is None:  # raised outside the transaction so the EXPIRED mark is kept
            raise InviteExpiredError()
        return result

    @staticmethod
    def _activate_from_token(token: str, actor_user_id: int) -> Optional[Dict[str, Any]]:
        user = User.objects.get(id=actor_user_id)
        
        # Lock row
        try:
            invite = TeamInvite.objects.select_for_update().select_related('team').get(
                token=token
            )
        except TeamInvite.DoesNotExist:
            raise InviteNotFoundError("Email invite not found")
        
        # Security check: the intended recipient only (a blank address never matches a blank address)
        if not invite.invited_email or invite.invited_email.lower() != (user.email or '').lower() \
                or (invite.invited_user_id and invite.invited_user_id != user.id):
            raise InviteForbiddenError()
        
        # Check status
        if invite.status == 'ACCEPTED':
            raise InviteAlreadyAcceptedError()

        if invite.status == 'EXPIRED' or invite.is_expired():
            invite.mark_expired_if_needed()
            return None
        
        if invite.status != 'PENDING':
            raise InviteNotFoundError("Invite is not in pending state")

        if invite.team.status != TeamStatus.ACTIVE:
            raise InviteNotFoundError("The team is no longer active")

        if invite.team.vnext_memberships.filter(user=user, status=MembershipStatus.ACTIVE).exists():
            invite.status, invite.responded_at = 'ACCEPTED', timezone.now()
            invite.save(update_fields=['status', 'responded_at'])
            raise InviteAlreadyAcceptedError()

        membership = join_team(invite.team, user, role=invite.role, source='email invite')
        TeamInvite.objects.filter(pk=invite.pk).update(status='ACCEPTED', responded_at=timezone.now(), invited_user=user)
        return TeamInviteService._joined(membership)

    @staticmethod
    @transaction.atomic
    def decline_email_invite(token: str, actor_user_id: int) -> Dict[str, Any]:
        """
        Decline an email-based TeamInvite.
        
        Marks invite as DECLINED.
        
        Args:
            token: UUID token from TeamInvite
            actor_user_id: User declining the invite
            
        Returns:
            Dict with success=True
            
        Raises:
            InviteNotFoundError: Token invalid
            InviteForbiddenError: Email doesn't match
            
        Query Budget: ≤6 queries
        """
        user = User.objects.get(id=actor_user_id)
        
        # Lock row
        try:
            invite = TeamInvite.objects.select_for_update().get(token=token)
        except TeamInvite.DoesNotExist:
            raise InviteNotFoundError("Email invite not found")
        
        # Security check
        if invite.invited_email.lower() != user.email.lower():
            raise InviteForbiddenError()
        
        # Must be PENDING
        if invite.status != 'PENDING':
            raise InviteNotFoundError("Invite is not in pending state")
        
        # Decline
        invite.status = 'DECLINED'
        invite.responded_at = timezone.now()
        invite.save(update_fields=['status', 'responded_at'])
        
        return {'success': True}
