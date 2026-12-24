"""
Team Invite Service - Phase D

Handles invite listing, acceptance, and decline operations for:
1. TeamMembership invites (status=INVITED)
2. TeamInvite records (email-based invites)
"""

from typing import Dict, List, Any, Optional
from django.db import transaction
from django.db.models import Q
from django.contrib.auth import get_user_model
from django.utils import timezone
from dataclasses import dataclass

from apps.organizations.models import Team, TeamMembership, TeamInvite, TeamMembershipEvent
from apps.organizations.choices import MembershipStatus, MembershipEventType, TeamStatus
from apps.organizations.services.roster_capacity import roster_full_message, roster_locked_message

User = get_user_model()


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
    def __init__(self):
        super().__init__(
            error_code="INVITE_FORBIDDEN",
            message="User not authorized for this invite",
            safe_message="You are not authorized to respond to this invitation."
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
            invited_email__iexact=user.email,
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

        _assert_no_active_game_membership(membership.user, membership.team)
        full = roster_locked_message(membership.team, membership.user) or roster_full_message(membership.team, membership.role)
        if full:
            raise InviteRosterFullError(full)
        
        # Accept: change status to ACTIVE
        membership.status = MembershipStatus.ACTIVE
        membership.save(update_fields=['status'])
        _close_invites(pairs, 'ACCEPTED')

        team = membership.team
        
        # Create JOINED event for audit trail
        TeamMembershipEvent.objects.create(
            membership=membership,
            team=team,
            user=membership.user,
            actor=membership.user,  # User accepted their own invite
            event_type=MembershipEventType.JOINED,
            new_role=membership.role,
            new_status=MembershipStatus.ACTIVE,
            metadata={'invite_accepted': True, 'invite_type': 'membership'},
        )
        
        # Return team details
        team_url = team.get_absolute_url()
        
        return {
            'team_id': team.id,
            'team_slug': team.slug,
            'team_name': team.name,
            'team_url': team_url,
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

        _assert_no_active_game_membership(user, invite.team)
        
        # Check if user already has membership (edge case: invited via both methods)
        existing_membership = TeamMembership.objects.filter(
            team=invite.team,
            user=user
        ).first()
        
        if existing_membership:
            if existing_membership.status == MembershipStatus.SUSPENDED:
                raise InviteForbiddenError()  # an old invitation never lifts a suspension
            if existing_membership.status == MembershipStatus.ACTIVE:
                # Already a member - just mark invite accepted
                invite.status = 'ACCEPTED'
                invite.responded_at = timezone.now()
                invite.save(update_fields=['status', 'responded_at'])
                raise InviteAlreadyAcceptedError()
            else:
                # Reactivate existing membership
                existing_membership.status = MembershipStatus.ACTIVE
                existing_membership.role = invite.role
                existing_membership.save(update_fields=['status', 'role'])
                
                # Create JOINED event for reactivation
                TeamMembershipEvent.objects.create(
                    membership=existing_membership,
                    team=invite.team,
                    user=user,
                    actor=user,
                    event_type=MembershipEventType.JOINED,
                    new_role=invite.role,
                    new_status=MembershipStatus.ACTIVE,
                    metadata={'invite_accepted': True, 'invite_type': 'email', 'reactivated': True},
                )
        else:
            # Create new membership
            membership = TeamMembership.objects.create(
                team=invite.team,
                user=user,
                role=invite.role,
                status=MembershipStatus.ACTIVE
            )
            
            # Create JOINED event for new membership
            TeamMembershipEvent.objects.create(
                membership=membership,
                team=invite.team,
                user=user,
                actor=user,
                event_type=MembershipEventType.JOINED,
                new_role=invite.role,
                new_status=MembershipStatus.ACTIVE,
                metadata={'invite_accepted': True, 'invite_type': 'email'},
            )
        
        # Mark invite accepted
        invite.status = 'ACCEPTED'
        invite.responded_at = timezone.now()
        invite.invited_user = user  # Link user
        invite.save(update_fields=['status', 'responded_at', 'invited_user'])
        
        # Return team details
        team = invite.team
        team_url = team.get_absolute_url()
        
        return {
            'team_id': team.id,
            'team_slug': team.slug,
            'team_name': team.name,
            'team_url': team_url,
            'role': invite.role,
        }
    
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
