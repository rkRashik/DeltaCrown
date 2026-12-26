"""
Registration Eligibility Service

Centralized service for checking if a user can register for a tournament.
Used by:
- Tournament detail page
- Tournament list cards
- Registration forms
- Template context processors

Ensures consistent eligibility logic across all views and templates.
"""

from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Tuple
from django.contrib.auth.models import User
from django.db.models import Count
from django.utils import timezone
from apps.tournaments.models import Tournament, Registration
from apps.tournaments.services.lineup_limits import lineup_limits
from apps.organizations.models import Team, TeamMembership
from apps.user_profile.models import UserProfile


class RegistrationEligibilityService:
    """
    Service for checking tournament registration eligibility.
    
    Provides a single source of truth for registration eligibility checks.
    """

    CAPACITY_BLOCKING_STATUSES = (
        Registration.PENDING,
        Registration.PAYMENT_SUBMITTED,
        Registration.CONFIRMED,
    )

    @staticmethod
    def _is_full_capacity(tournament: Tournament) -> bool:
        """Evaluate capacity from live registrations to avoid stale denormalized counters."""
        if tournament.max_participants <= 0:
            return False

        active_count = Registration.objects.filter(
            tournament=tournament,
            status__in=RegistrationEligibilityService.CAPACITY_BLOCKING_STATUSES,
            is_deleted=False,
        ).count()
        return active_count >= tournament.max_participants
    
    @staticmethod
    def _waitlist_is_full(tournament: Tournament) -> bool:
        """``max_waitlist_size`` above zero caps the waitlist (zero keeps it unlimited, as the field's help text says)."""
        cap = int(getattr(tournament, 'max_waitlist_size', 0) or 0)
        if cap <= 0:
            return False
        return Registration.objects.filter(tournament=tournament, status=Registration.WAITLISTED, is_deleted=False).count() >= cap

    @staticmethod
    def check_eligibility(tournament: Tournament, user: Optional[User]) -> Dict:
        """
        Check if a user can register for a tournament.
        
        Args:
            tournament: Tournament to check
            user: User attempting to register
            
        Returns:
            Dict with:
            - can_register (bool): Whether user can register
            - reason (str): Reason why they can't (if can_register=False)
            - status (str): Status code for UI logic
            - registration (Registration|None): Existing registration if any
            - action_url (str): URL for next action
            - action_label (str): Label for action button
        """
        # Default response
        result = {
            'can_register': False,
            'reason': '',
            'status': 'unknown',
            'registration': None,
            'action_url': '',
            'action_label': 'View Details',
        }
        
        # Check if user is authenticated
        if not user or not user.is_authenticated:
            result.update({
                'reason': 'You must be logged in to register.',
                'status': 'not_authenticated',
                'action_url': '/account/login/',
                'action_label': 'Login to Register',
            })
            return result
        
        # Check for existing registration (user-level for solo, or team-level for team tournaments)
        registration = Registration.objects.filter(
            tournament=tournament,
            user=user,
            is_deleted=False
        ).exclude(
            status__in=[Registration.CANCELLED, Registration.REJECTED]
        ).first()
        
        if registration:
            result.update({
                'reason': 'You are already registered for this tournament.',
                'status': 'already_registered',
                'registration': registration,
                'action_url': f'/tournaments/{tournament.slug}/lobby/',
                'action_label': 'Enter Lobby',
            })
            return result
        
        # For team tournaments, also check if user's team is registered (even if another member registered it)
        if tournament.participation_type == Tournament.TEAM:
            try:
                user_profile = UserProfile.objects.filter(user=user).first()
                if user_profile:
                    # Get all user's teams for this game
                    from apps.organizations.models import Team, TeamMembership
                    user_team_ids = TeamMembership.objects.filter(
                        user=user_profile.user,
                        status=TeamMembership.Status.ACTIVE
                    ).values_list('team_id', flat=True)
                    
                    # Check if any of user's teams are registered
                    team_registration = Registration.objects.filter(
                        tournament=tournament,
                        team_id__in=user_team_ids,
                        is_deleted=False
                    ).exclude(
                        status__in=[Registration.CANCELLED, Registration.REJECTED]
                    ).first()
                    
                    if team_registration:
                        result.update({
                            'reason': 'Your team is already registered for this tournament.',
                            'status': 'team_already_registered',
                            'registration': team_registration,
                            'action_url': f'/tournaments/{tournament.slug}/lobby/',
                            'action_label': 'Enter Lobby',
                        })
                        return result
            except Exception:
                pass  # Continue with other checks if team check fails
        
        # Check tournament status
        if tournament.status == Tournament.COMPLETED:
            result.update({
                'reason': 'This tournament has ended.',
                'status': 'completed',
                'action_url': f'/tournaments/{tournament.slug}/results/',
                'action_label': 'View Results',
            })
            return result
        
        if tournament.status == Tournament.CANCELLED:
            result.update({
                'reason': 'This tournament has been cancelled.',
                'status': 'cancelled',
                'action_url': f'/tournaments/{tournament.slug}/',
                'action_label': 'View Details',
            })
            return result
        
        if tournament.status not in [Tournament.REGISTRATION_OPEN, Tournament.PUBLISHED] or tournament.draw_entry_locked():
            result.update({
                'reason': 'Registration is not currently open.',
                'status': 'registration_closed',
                'action_url': f'/tournaments/{tournament.slug}/',
                'action_label': 'View Details',
            })
            return result

        now = timezone.now()
        if tournament.registration_start and now < tournament.registration_start:
            result.update({
                'reason': f'Registration opens on {timezone.localtime(tournament.registration_start).strftime("%b %d, %Y at %I:%M %p")}.',
                'status': 'registration_not_started',
                'action_url': f'/tournaments/{tournament.slug}/',
                'action_label': 'View Details',
            })
            return result
        if tournament.registration_end and now > tournament.registration_end:
            result.update({
                'reason': 'The registration period has ended.',
                'status': 'registration_ended',
                'action_url': f'/tournaments/{tournament.slug}/',
                'action_label': 'View Details',
            })
            return result

        # Check capacity using live registrations so CTA state matches rendered slots.
        is_full_capacity = RegistrationEligibilityService._is_full_capacity(tournament)
        if is_full_capacity and RegistrationEligibilityService._waitlist_is_full(tournament):
            result.update({
                'reason': 'This tournament is full and its waitlist is full too.',
                'status': 'waitlist_full',
                'action_url': f'/tournaments/{tournament.slug}/',
                'action_label': 'View Details',
            })
            return result
        if is_full_capacity:
            # Allow waitlist registration ΓÇö don't block, just hint
            result.update({
                'can_register': True,
                'reason': 'This tournament is full. You will be placed on the waitlist.',
                'status': 'full_waitlist',
                'action_url': f'/tournaments/{tournament.slug}/register/?waitlist=1',
                'action_label': 'Join Waitlist',
            })
            # Don't return ΓÇö team tournaments may still fail eligibility checks below.
        
        # Team tournament eligibility checks
        if tournament.participation_type == Tournament.TEAM:
            # Check if guest teams are allowed ΓÇö if user has no team but guest slots remain, allow
            allows_guest = getattr(tournament, 'max_guest_teams', 0) and tournament.max_guest_teams > 0
            
            team_check = RegistrationEligibilityService._check_team_eligibility(
                tournament, user
            )
            
            if not team_check['eligible']:
                # If guest teams are allowed and the failure is about having no team
                # or no permission, offer guest team path as fallback
                if allows_guest and team_check['status'] in ('no_team', 'no_eligible_team', 'no_permission', 'no_profile'):
                    current_guest_count = Registration.objects.filter(
                        tournament=tournament,
                        is_guest_team=True,
                        is_deleted=False,
                    ).exclude(
                        status__in=[Registration.CANCELLED, Registration.REJECTED]
                    ).count()
                    
                    if current_guest_count < tournament.max_guest_teams:
                        # User can register as a guest team
                        result.update({
                            'can_register': True,
                            'reason': (
                                f"{team_check['reason']} "
                                f"You can register as a guest team instead "
                                f"({tournament.max_guest_teams - current_guest_count} guest slot(s) remaining)."
                            ),
                            'status': 'guest_team_eligible',
                            'action_url': f'/tournaments/{tournament.slug}/register/?guest=1',
                            'action_label': 'Register as Guest Team',
                        })
                        return result
                
                result.update({
                    'can_register': False,
                    'reason': team_check['reason'],
                    'status': team_check['status'],
                    'action_type': team_check.get('action_type', ''),
                    'action_url': team_check.get('action_url', f'/tournaments/{tournament.slug}/'),
                    'action_label': team_check.get('action_label', 'View Details'),
                })
                return result
        
        # User is eligible to register (or join waitlist if full).
        if is_full_capacity:
            result.update({
                'can_register': True,
                'reason': 'This tournament is full. You will be placed on the waitlist.',
                'status': 'full_waitlist',
                'action_url': f'/tournaments/{tournament.slug}/register/?waitlist=1',
                'action_label': 'Join Waitlist',
            })
        else:
            result.update({
                'can_register': True,
                'reason': '',
                'status': 'eligible',
                'action_url': f'/tournaments/{tournament.slug}/register/',
                'action_label': 'Register Now',
            })

        return result

    @staticmethod
    def check_eligibility_bulk(
        tournaments: Iterable[Tournament],
        user: Optional[User],
    ) -> Dict[int, Dict]:
        """
        Bulk variant of check_eligibility. Pre-fetches every per-user dataset
        once and answers each tournament in memory. Returns a dict keyed by
        tournament_id mirroring the per-tournament shape of check_eligibility.

        Egress: ~7 queries total regardless of len(tournaments).
        Per-tournament work is in-memory only.
        """
        tournament_list = list(tournaments)
        if not user or not user.is_authenticated:
            unauth = {
                'can_register': False,
                'reason': 'You must be logged in to register.',
                'status': 'not_authenticated',
                'registration': None,
                'action_url': '/account/login/',
                'action_label': 'Login to Register',
            }
            return {t.id: dict(unauth) for t in tournament_list}

        if not tournament_list:
            return {}

        tournament_ids = [t.id for t in tournament_list]
        team_tournament_ids = [
            t.id for t in tournament_list if t.participation_type == Tournament.TEAM
        ]

        user_profile = UserProfile.objects.filter(user=user).first()

        # Solo registrations across all tournaments — single query.
        # Most-recent-first so dict insertion gives us the latest per tournament.
        solo_regs = list(
            Registration.objects.filter(
                tournament_id__in=tournament_ids,
                user=user,
                is_deleted=False,
            ).exclude(
                status__in=[Registration.CANCELLED, Registration.REJECTED],
            ).order_by('-created_at')
        )
        user_solo_regs: Dict[int, Registration] = {}
        for r in solo_regs:
            user_solo_regs.setdefault(r.tournament_id, r)

        # Capacity counts grouped per tournament — single query.
        capacity_counts = dict(
            Registration.objects.filter(
                tournament_id__in=tournament_ids,
                status__in=RegistrationEligibilityService.CAPACITY_BLOCKING_STATUSES,
                is_deleted=False,
            ).values('tournament_id')
            .annotate(c=Count('id'))
            .values_list('tournament_id', 'c')
        )

        # Guest team counts grouped per tournament — single query.
        guest_counts: Dict[int, int] = {}
        if team_tournament_ids:
            guest_counts = dict(
                Registration.objects.filter(
                    tournament_id__in=team_tournament_ids,
                    is_guest_team=True,
                    is_deleted=False,
                ).exclude(
                    status__in=[Registration.CANCELLED, Registration.REJECTED],
                ).values('tournament_id')
                .annotate(c=Count('id'))
                .values_list('tournament_id', 'c')
            )

        # Team-tournament-only datasets.
        membership_by_team: Dict[int, TeamMembership] = {}
        teams_by_game: Dict[int, List[Team]] = defaultdict(list)
        team_active_members: Dict[int, int] = {}
        team_regs_by_tournament: Dict[int, Dict[int, Registration]] = defaultdict(dict)
        ceo_org_ids: set = set()
        all_org_ids: set = set()

        if team_tournament_ids and user_profile:
            from apps.organizations.models import Organization, OrganizationMembership

            direct_memberships = list(
                TeamMembership.objects.filter(
                    user=user_profile.user,
                    status=TeamMembership.Status.ACTIVE,
                ).select_related('team')
            )
            membership_by_team = {m.team_id: m for m in direct_memberships}
            direct_team_ids = {
                m.team_id for m in direct_memberships
                if m.team and getattr(m.team, 'status', None) == 'ACTIVE'
            }

            ceo_org_ids = set(
                Organization.objects.filter(ceo=user).values_list('id', flat=True)
            )
            staff_org_ids = set(
                OrganizationMembership.objects.filter(
                    user=user, role__in=['CEO', 'MANAGER'],
                ).values_list('organization_id', flat=True)
            )
            all_org_ids = ceo_org_ids | staff_org_ids

            org_team_ids: set = set()
            if all_org_ids:
                org_team_ids = set(
                    Team.objects.filter(
                        organization_id__in=all_org_ids, status='ACTIVE',
                    ).values_list('id', flat=True)
                )

            combined_team_ids = direct_team_ids | org_team_ids
            if combined_team_ids:
                # One fetch for every team the user could possibly act on.
                all_teams = list(
                    Team.objects.filter(id__in=combined_team_ids)
                    .only('id', 'name', 'slug', 'game_id', 'organization_id',
                          'created_by_id', 'status')
                )
                for t in all_teams:
                    teams_by_game[t.game_id].append(t)

                # Active member counts in one grouped query.
                team_active_members = dict(
                    TeamMembership.objects.filter(
                        team_id__in=combined_team_ids,
                        status=TeamMembership.Status.ACTIVE,
                    ).values('team_id')
                    .annotate(c=Count('id'))
                    .values_list('team_id', 'c')
                )

                # Team registrations across all tournaments in one query.
                for r in Registration.objects.filter(
                    tournament_id__in=team_tournament_ids,
                    team_id__in=combined_team_ids,
                    is_deleted=False,
                ).exclude(
                    status__in=[Registration.CANCELLED, Registration.REJECTED],
                ).order_by('-created_at'):
                    team_regs_by_tournament[r.tournament_id].setdefault(r.team_id, r)

        # Per-tournament resolution — pure in-memory work from here.
        bulk_now = timezone.now()
        result_map: Dict[int, Dict] = {}
        for tournament in tournament_list:
            result = {
                'can_register': False,
                'reason': '',
                'status': 'unknown',
                'registration': None,
                'action_url': '',
                'action_label': 'View Details',
            }

            existing = user_solo_regs.get(tournament.id)
            if existing:
                result.update({
                    'reason': 'You are already registered for this tournament.',
                    'status': 'already_registered',
                    'registration': existing,
                    'action_url': f'/tournaments/{tournament.slug}/lobby/',
                    'action_label': 'Enter Lobby',
                })
                result_map[tournament.id] = result
                continue

            if tournament.participation_type == Tournament.TEAM:
                team_regs_for_t = team_regs_by_tournament.get(tournament.id) or {}
                if team_regs_for_t:
                    team_registration = next(iter(team_regs_for_t.values()))
                    result.update({
                        'reason': 'Your team is already registered for this tournament.',
                        'status': 'team_already_registered',
                        'registration': team_registration,
                        'action_url': f'/tournaments/{tournament.slug}/lobby/',
                        'action_label': 'Enter Lobby',
                    })
                    result_map[tournament.id] = result
                    continue

            if tournament.status == Tournament.COMPLETED:
                result.update({
                    'reason': 'This tournament has ended.',
                    'status': 'completed',
                    'action_url': f'/tournaments/{tournament.slug}/results/',
                    'action_label': 'View Results',
                })
                result_map[tournament.id] = result
                continue

            if tournament.status == Tournament.CANCELLED:
                result.update({
                    'reason': 'This tournament has been cancelled.',
                    'status': 'cancelled',
                    'action_url': f'/tournaments/{tournament.slug}/',
                    'action_label': 'View Details',
                })
                result_map[tournament.id] = result
                continue

            if tournament.status not in [Tournament.REGISTRATION_OPEN, Tournament.PUBLISHED] or tournament.draw_entry_locked():
                result.update({
                    'reason': 'Registration is not currently open.',
                    'status': 'registration_closed',
                    'action_url': f'/tournaments/{tournament.slug}/',
                    'action_label': 'View Details',
                })
                result_map[tournament.id] = result
                continue

            if tournament.registration_start and bulk_now < tournament.registration_start:
                result.update({
                    'reason': f'Registration opens on {timezone.localtime(tournament.registration_start).strftime("%b %d, %Y at %I:%M %p")}.',
                    'status': 'registration_not_started',
                    'action_url': f'/tournaments/{tournament.slug}/',
                    'action_label': 'View Details',
                })
                result_map[tournament.id] = result
                continue
            if tournament.registration_end and bulk_now > tournament.registration_end:
                result.update({
                    'reason': 'The registration period has ended.',
                    'status': 'registration_ended',
                    'action_url': f'/tournaments/{tournament.slug}/',
                    'action_label': 'View Details',
                })
                result_map[tournament.id] = result
                continue

            is_full = (
                tournament.max_participants > 0
                and capacity_counts.get(tournament.id, 0) >= tournament.max_participants
            )
            if is_full:
                result.update({
                    'can_register': True,
                    'reason': 'This tournament is full. You will be placed on the waitlist.',
                    'status': 'full_waitlist',
                    'action_url': f'/tournaments/{tournament.slug}/register/?waitlist=1',
                    'action_label': 'Join Waitlist',
                })

            if tournament.participation_type == Tournament.TEAM:
                team_check = RegistrationEligibilityService._team_eligibility_from_cache(
                    tournament=tournament,
                    user=user,
                    user_profile=user_profile,
                    teams_by_game=teams_by_game,
                    membership_by_team=membership_by_team,
                    ceo_org_ids=ceo_org_ids,
                    all_org_ids=all_org_ids,
                    team_active_members=team_active_members,
                )
                if not team_check['eligible']:
                    allows_guest = (
                        getattr(tournament, 'max_guest_teams', 0)
                        and tournament.max_guest_teams > 0
                    )
                    if allows_guest and team_check['status'] in (
                        'no_team', 'no_eligible_team', 'no_permission', 'no_profile',
                    ):
                        current_guest = guest_counts.get(tournament.id, 0)
                        if current_guest < tournament.max_guest_teams:
                            remaining = tournament.max_guest_teams - current_guest
                            result.update({
                                'can_register': True,
                                'reason': (
                                    f"{team_check['reason']} "
                                    f"You can register as a guest team instead "
                                    f"({remaining} guest slot(s) remaining)."
                                ),
                                'status': 'guest_team_eligible',
                                'action_url': f'/tournaments/{tournament.slug}/register/?guest=1',
                                'action_label': 'Register as Guest Team',
                            })
                            result_map[tournament.id] = result
                            continue

                    result.update({
                        'can_register': False,
                        'reason': team_check['reason'],
                        'status': team_check['status'],
                        'action_url': team_check.get(
                            'action_url', f'/tournaments/{tournament.slug}/',
                        ),
                        'action_label': team_check.get('action_label', 'View Details'),
                    })
                    result_map[tournament.id] = result
                    continue

            if not is_full:
                result.update({
                    'can_register': True,
                    'reason': '',
                    'status': 'eligible',
                    'action_url': f'/tournaments/{tournament.slug}/register/',
                    'action_label': 'Register Now',
                })

            result_map[tournament.id] = result

        return result_map

    @staticmethod
    def _team_eligibility_from_cache(
        *,
        tournament: Tournament,
        user: User,
        user_profile: Optional[UserProfile],
        teams_by_game: Dict[int, List[Team]],
        membership_by_team: Dict[int, TeamMembership],
        ceo_org_ids: set,
        all_org_ids: set,
        team_active_members: Dict[int, int],
    ) -> Dict:
        """
        Pure in-memory team-eligibility resolver used by check_eligibility_bulk.
        Mirrors the success/failure shape of _check_team_eligibility but issues
        zero database queries — every input is pre-fetched by the bulk caller.
        """
        if not user_profile:
            return {
                'eligible': False,
                'reason': 'You need to complete your profile before registering.',
                'status': 'no_profile',
                'action_url': '/me/settings/profile/',
                'action_label': 'Complete Profile',
            }

        game_teams = teams_by_game.get(tournament.game_id, [])
        team_with_permission: Optional[Team] = None
        for t in game_teams:
            membership = membership_by_team.get(t.id)
            is_ceo = bool(t.organization_id) and t.organization_id in ceo_org_ids
            is_creator = t.created_by_id == user.id
            is_org_staff = bool(t.organization_id) and t.organization_id in all_org_ids
            has_role = False
            if membership:
                role_ok = membership.role in [
                    TeamMembership.Role.OWNER,
                    TeamMembership.Role.MANAGER,
                ]
                try:
                    perm_ok = membership.has_permission('register_tournaments')
                except Exception:
                    perm_ok = False
                has_role = role_ok or perm_ok
            if is_creator or is_ceo or is_org_staff or has_role:
                team_with_permission = t
                break

        if not team_with_permission:
            if not game_teams:
                game_name = getattr(getattr(tournament, 'game', None), 'name', 'this game')
                return {
                    'eligible': False,
                    'reason': f'You need to join a {game_name} team to register.',
                    'status': 'no_team',
                    'action_url': '/teams/create/',
                    'action_label': 'Create Team',
                }
            return {
                'eligible': False,
                'reason': "You don't have permission to register any of your teams.",
                'status': 'no_permission',
                'action_type': 'contact_captain',
                'action_url': '/teams/',
                'action_label': 'View Teams',
            }

        min_team_size = lineup_limits(tournament)['min_players']
        active_count = team_active_members.get(team_with_permission.id, 0)
        if active_count < min_team_size:
            return {
                'eligible': False,
                'reason': f'Your team needs at least {min_team_size} members.',
                'status': 'roster_too_small',
                'action_url': f'/teams/{team_with_permission.slug}/',
                'action_label': 'Manage Team',
            }

        return {'eligible': True, 'reason': '', 'status': 'eligible'}

    @staticmethod
    def _check_team_eligibility(tournament: Tournament, user: User) -> Dict:
        """
        Check team-specific eligibility for a tournament.
        
        Returns:
            Dict with eligible (bool), reason (str), status (str)
        """
        try:
            # Get user profile
            user_profile = UserProfile.objects.filter(user=user).first()
            if not user_profile:
                return {
                    'eligible': False,
                    'reason': 'You need to complete your profile before registering.',
                    'status': 'no_profile',
                    'action_url': '/me/settings/profile/',
                    'action_label': 'Complete Profile',
                }
            
            # Get user's teams for this game (direct membership)
            user_teams = Team.objects.filter(
                game_id=tournament.game_id,
                vnext_memberships__user=user_profile.user,
                vnext_memberships__status=TeamMembership.Status.ACTIVE,
                status='ACTIVE'
            ).distinct()
            
            # Also include teams from orgs where user is CEO/MANAGER
            # (CEO may not have a direct TeamMembership)
            from apps.organizations.models import Organization, OrganizationMembership
            ceo_org_ids = set(
                Organization.objects.filter(ceo=user).values_list('id', flat=True)
            )
            staff_org_ids = set(
                OrganizationMembership.objects.filter(
                    user=user, role__in=['CEO', 'MANAGER']
                ).values_list('organization_id', flat=True)
            )
            all_org_ids = ceo_org_ids | staff_org_ids
            
            org_teams = Team.objects.filter(
                game_id=tournament.game_id,
                organization_id__in=all_org_ids,
                status='ACTIVE'
            ).distinct() if all_org_ids else Team.objects.none()
            
            # Combine both querysets
            combined_team_ids = set(user_teams.values_list('id', flat=True)) | set(org_teams.values_list('id', flat=True))
            all_teams = Team.objects.filter(id__in=combined_team_ids) if combined_team_ids else Team.objects.none()
            
            # Check if user has permission to register any team.
            # Prefer vNext organizations team graph, then fall back to legacy teams graph.
            team_with_permission = None

            if all_teams.exists():
                for team in all_teams:
                    membership = TeamMembership.objects.filter(
                        team=team,
                        user=user_profile.user,
                        status=TeamMembership.Status.ACTIVE
                    ).first()

                    is_ceo = team.organization_id and team.organization_id in ceo_org_ids
                    is_creator = team.created_by_id == user.id
                    is_org_staff = team.organization_id and team.organization_id in all_org_ids

                    if is_creator or is_ceo or is_org_staff or (membership and (
                        membership.role in [
                            TeamMembership.Role.OWNER,
                            TeamMembership.Role.MANAGER,
                        ] or membership.has_permission('register_tournaments')
                    )):
                        team_with_permission = team
                        break

            if not team_with_permission:
                if not all_teams.exists():
                    return {
                        'eligible': False,
                        'reason': f'You need to join a {tournament.game.name} team to register.',
                        'status': 'no_team',
                        'action_url': '/teams/create/',
                        'action_label': 'Create Team',
                    }
                return {
                    'eligible': False,
                    'reason': "You don't have permission to register any of your teams.",
                    'status': 'no_permission',
                    'action_type': 'contact_captain',
                    'action_url': '/teams/',
                    'action_label': 'View Teams',
                }

            # Check if team is already registered
            team_registration = Registration.objects.filter(
                tournament=tournament,
                team_id=team_with_permission.id,
                is_deleted=False
            ).exclude(
                status__in=[Registration.CANCELLED, Registration.REJECTED]
            ).first()
            
            if team_registration:
                return {
                    'eligible': False,
                    'reason': f'Your team "{team_with_permission.name}" is already registered.',
                    'status': 'team_already_registered',
                    'action_url': f'/tournaments/{tournament.slug}/lobby/',
                    'action_label': 'Enter Lobby',
                }
            
            # Check team roster size
            # ============================================================================
            # ADAPTER MIGRATION POINT (P3-T3): Roster validation now uses TeamAdapter
            # This routes to either legacy teams or vNext organizations based on flags
            # ============================================================================
            from apps.organizations.adapters import team_adapter as team_adapter_module
            from apps.organizations.adapters.flags import should_use_vnext_routing

            use_vnext_roster = should_use_vnext_routing(team_with_permission.id)

            if use_vnext_roster:
                from apps.organizations.adapters.team_adapter import TeamAdapter
                from apps.organizations.services.exceptions import TeamServiceError

                try:
                    adapter = TeamAdapter()
                    validation_result = adapter.validate_roster(
                        team_id=team_with_permission.id,
                        tournament_id=tournament.id,
                        game_id=tournament.game.id if hasattr(tournament, 'game') else None,
                    )

                    # Adapter returns: {'is_valid': bool, 'errors': [], 'warnings': [], 'roster_data': {}}
                    if not validation_result['is_valid']:
                        # Convert technical adapter errors to user-friendly messages
                        roster_data = validation_result.get('roster_data', {})
                        active_count = roster_data.get('active_count', 0)
                        raw_error = validation_result['errors'][0] if validation_result['errors'] else ''

                        if 'below minimum' in raw_error.lower() or 'roster size' in raw_error.lower():
                            # Extract min from roster_data or parse from error
                            import re
                            min_match = re.search(r'minimum\s*\((\d+)\)', raw_error)
                            min_size = int(min_match.group(1)) if min_match else 1
                            if active_count == 0:
                                error_msg = (
                                    f'Your team "{team_with_permission.name}" has no active members. '
                                    f'You need at least {min_size} member(s) to register.'
                                )
                            else:
                                error_msg = (
                                    f'Your team "{team_with_permission.name}" needs at least {min_size} '
                                    f'active members ({active_count} currently).'
                                )
                        else:
                            error_msg = raw_error or 'Team roster does not meet requirements.'

                        return {
                            'eligible': False,
                            'reason': error_msg,
                            'status': 'roster_invalid',
                            'action_url': f'/teams/{team_with_permission.slug}/',
                            'action_label': 'Manage Team',
                        }

                except (NotImplementedError, TeamServiceError):
                    return {
                        'eligible': False,
                        'reason': 'Team roster validation is unavailable. Please try again.',
                        'status': 'roster_validation_error',
                        'action_url': f'/teams/{team_with_permission.slug}/',
                        'action_label': 'Manage Team',
                    }
            else:
                # Legacy routing path: record routing decision without invoking adapter.
                team_adapter_module.record_routing_decision(
                    team_with_permission.id,
                    'legacy',
                    team_adapter_module.get_routing_reason(team_with_permission.id),
                    0.0,
                )

                if hasattr(team_with_permission, 'vnext_memberships'):
                    active_count = team_with_permission.vnext_memberships.filter(status='ACTIVE').count()
                else:
                    active_count = team_with_permission.memberships.filter(status='ACTIVE').count()

                min_team_size = lineup_limits(tournament)['min_players']
                if active_count < min_team_size:
                    return {
                        'eligible': False,
                        'reason': f'Your team needs at least {min_team_size} members.',
                        'status': 'roster_too_small',
                        'action_url': f'/teams/{team_with_permission.slug}/',
                        'action_label': 'Manage Team',
                    }
            
            return {'eligible': True, 'reason': '', 'status': 'eligible'}
            
        except Exception as e:
            return {
                'eligible': False,
                'reason': 'Error checking eligibility. Please try again.',
                'status': 'error',
            }
