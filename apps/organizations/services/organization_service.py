"""
OrganizationService - Service layer for Organization operations (vNext system).

Organizations are professional entities that own multiple teams across games.
This service handles organization lifecycle, membership management, and
team ownership operations.

Performance Targets (p95 latency):
- Simple reads (get_organization): <50ms, ≤3 queries
- Complex reads (list_teams): <100ms, ≤5 queries
- Writes (create_organization): <100ms, ≤5 queries
"""

from typing import Any, Dict, List, Optional
from dataclasses import dataclass

from .exceptions import (
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
    ConflictError,
    OrganizationServiceError,
)


# ============================================================================
# DATA TRANSFER OBJECTS (DTOs)
# ============================================================================

@dataclass
class OrganizationInfo:
    """
    Display-ready organization metadata.
    
    Used by: user_profile (org cards), leaderboards (org rankings),
             tournaments (org team listings).
    """
    organization_id: int
    name: str
    slug: str
    logo_url: Optional[str]
    badge_url: Optional[str]
    is_verified: bool
    ceo_user_id: int
    ceo_username: str
    team_count: int
    created_date: str  # ISO 8601 format


@dataclass
class OrganizationMember:
    """
    Organization membership with role and permissions.
    
    Used by: organization dashboard, permission checks.
    """
    user_id: int
    username: str
    display_name: str
    role: str  # CEO, ADMIN, MANAGER, ANALYST, VIEWER
    permissions: List[str]
    joined_date: str  # ISO 8601 format


# ============================================================================
# ORGANIZATIONSERVICE - PUBLIC API
# ============================================================================

class OrganizationService:
    """
    Unified service layer for Organization operations.
    
    Organizations are vNext-only (no legacy equivalent). All methods
    query apps.organizations models exclusively.
    
    Thread Safety: All methods are thread-safe (no shared mutable state).
    """
    
    # ========================================================================
    # ORGANIZATION LIFECYCLE
    # ========================================================================
    
    @staticmethod
    def create_organization(
        *,
        name: str,
        ceo_user_id: int,
        slug: Optional[str] = None,
        logo: Optional[Any] = None,
        description: Optional[str] = None,
        website: Optional[str] = None,
        twitter: Optional[str] = None,
        tag: str = '',
        # Profile fields (OrganizationProfile)
        founded_year: Optional[int] = None,
        organization_type: str = 'club',
        hq_city: str = '',
        hq_address: str = '',
        business_email: str = '',
        trade_license: str = '',
        region_code: str = 'BD',
        discord_link: str = '',
        instagram: str = '',
        facebook: str = '',
        youtube: str = '',
        currency: str = 'BDT',
        payout_method: str = 'mobile',
        brand_color: str = '',
    ) -> int:
        """
        Create a new professional organization.
        
        Args:
            name: Organization legal/brand name (e.g., 'SYNTAX', 'Cloud9 BD')
            ceo_user_id: User who will own/manage the organization
            slug: URL-safe identifier (auto-generated from name if omitted)
            logo: Organization logo file (optional)
            description: Organization bio/mission statement (optional)
            website: Official website URL (optional)
            twitter: Twitter handle without @ (optional)
            tag: Short tag shown next to the name (e.g., 'SYN') (optional)
            founded_year: Year organization was established (optional)
            organization_type: club | pro | guild (default: 'club')
            hq_city: City where organization is based (optional)
            hq_address: Full HQ address for Pro orgs (optional)
            business_email: Official business email for Pro orgs (optional)
            trade_license: Trade license / BIN / TIN number (optional)
            region_code: ISO country code, e.g., 'BD', 'US' (default: 'BD')
            discord_link: Discord community invite link (optional)
            instagram: Instagram handle or URL (optional)
            facebook: Facebook page URL (optional)
            youtube: YouTube channel URL (optional)
            currency: Primary ledger currency (default: 'BDT')
            payout_method: mobile | bank (default: 'mobile')
            brand_color: Primary brand color hex code (optional)
        
        Returns:
            New organization ID (integer primary key)
        
        Raises:
            NotFoundError: If ceo_user_id does not exist
            ValidationError: If name is invalid (empty, too long, special chars)
            ConflictError: If slug or name already exists
            PermissionDeniedError: If user already owns an organization
        
        Performance Notes:
            - Target: <100ms (p95), ≤5 queries
            - Slug generation may require counter increment for uniqueness
            - Auto-creates OrganizationProfile + OrganizationRanking
        
        Security Notes:
            - User ownership validated (ceo_user_id must exist)
            - Prevents multiple organization ownership (one CEO per user)
            - Name/slug validated for injection attacks
        
        Business Rules:
            - One user can own max 1 organization (CEO role)
            - Organization name must be globally unique
            - Slug auto-generated if not provided (slugify + uniqueness check)
            - OrganizationProfile created with all Step 2-4 wizard fields
            - Verified badge granted manually by platform admins (separate flow)
        
        Example:
            org_id = OrganizationService.create_organization(
                name="SYNTAX Esports",
                ceo_user_id=request.user.id,
                description="Professional esports organization",
                organization_type="pro",
                region_code="BD",
                currency="BDT",
            )
        """
        from django.db import transaction
        from django.contrib.auth import get_user_model
        from django.utils.text import slugify
        from apps.organizations.models import Organization, OrganizationMembership, OrganizationRanking
        from apps.organizations.models.organization_profile import OrganizationProfile
        
        User = get_user_model()
        
        # Validation: Name cannot be empty or too long
        if not name or not name.strip():
            raise ValidationError(
                message="Organization name cannot be empty",
                error_code="INVALID_ORG_NAME",
                details={"name": name}
            )
        
        if len(name) > 100:
            raise ValidationError(
                message="Organization name too long (max 100 characters)",
                error_code="INVALID_ORG_NAME",
                details={"name": name, "length": len(name)}
            )
        
        clean = OrganizationService._clean_settings_payload({
            'name': name, 'description': description or '', 'tag': tag, 'logo': logo, 'website': website or '',
            'twitter': twitter or '', 'founded_year': founded_year, 'organization_type': organization_type or 'club',
            'hq_city': hq_city, 'region_code': region_code or 'BD', 'business_email': business_email,
            'discord_link': discord_link, 'instagram': instagram, 'facebook': facebook, 'youtube': youtube,
            'currency': currency or 'BDT', 'payout_method': payout_method or 'mobile', 'brand_color': brand_color,
        })
        name = clean['name']

        # Validation: Check if user exists (1 query)
        try:
            ceo = User.objects.get(id=ceo_user_id)
        except User.DoesNotExist:
            raise NotFoundError(
                message=f"User not found: id={ceo_user_id}",
                resource_type="User",
                resource_id=ceo_user_id
            )
        
        # Validation: Check if user already owns an organization
        # Check both OrganizationMembership CEO role AND Organization.ceo FK
        # to guard against data inconsistency between the two
        existing_ceo_membership = OrganizationMembership.objects.filter(
            user=ceo,
            role='CEO'
        ).select_related('organization').first()
        
        existing_org_as_ceo = Organization.objects.filter(ceo=ceo).first()
        
        if existing_ceo_membership or existing_org_as_ceo:
            # Determine which org they own for the error message
            owned_org = (
                existing_ceo_membership.organization if existing_ceo_membership
                else existing_org_as_ceo
            )
            raise PermissionDeniedError(
                message=f"User {ceo.username} already owns organization '{owned_org.name}' (id={owned_org.id})",
                error_code="USER_ALREADY_CEO",
                safe_message=f"You already own \"{owned_org.name}\". Each user can only be CEO of one organization.",
                details={
                    "ceo_user_id": ceo_user_id,
                    "username": ceo.username,
                    "existing_organization_id": owned_org.id,
                    "existing_organization_name": owned_org.name,
                    "existing_organization_slug": owned_org.slug,
                }
            )
        
        # A name with no Latin letters gives no address, so the owner has to type one.
        slug = OrganizationService._clean_slug(slug or slugify(name)[:50].strip('-'))
        
        # Atomic transaction: Create org + CEO membership + ranking (1 query for create)
        with transaction.atomic():
            # Check slug uniqueness
            if OrganizationService._slug_taken(slug):
                raise ConflictError(
                    message=f"Organization slug already exists: {slug}",
                    error_code="SLUG_CONFLICT",
                    safe_message="That address is taken. Try another one.",
                    details={"slug": slug, "name": name, "field": "slug"}
                )
            
            # Check name uniqueness
            if Organization.objects.filter(name__iexact=name).exists():
                raise ConflictError(
                    message=f"Organization name already exists: {name}",
                    error_code="NAME_CONFLICT",
                    safe_message="Another organization already uses that name.",
                    details={"name": name, "field": "name"}
                )
            
            # Create organization
            org = Organization.objects.create(
                name=name,
                slug=slug,
                ceo=ceo,
                logo=logo or None,
                description=clean['description'],
                website=clean['website'],
                twitter=clean['twitter'],
            )
            
            # Create CEO membership
            OrganizationMembership.objects.create(
                organization=org,
                user=ceo,
                role='CEO',
                permissions={}  # Full permissions implied by CEO role
            )
            
            # Create organization profile with wizard fields
            OrganizationProfile.objects.create(
                organization=org,
                hq_address=hq_address or '',
                trade_license=trade_license or '',
                **{f: clean[f] for f in (
                    'tag', 'founded_year', 'organization_type', 'hq_city', 'region_code', 'business_email',
                    'discord_link', 'instagram', 'facebook', 'youtube', 'currency', 'payout_method', 'brand_color')},
            )
            
            # Create initial ranking (if OrganizationRanking model requires manual creation)
            # Note: If post_save signal auto-creates ranking, this is redundant
            try:
                OrganizationRanking.objects.get_or_create(
                    organization=org,
                    defaults={
                        'current_cp': 0,
                        'season_cp': 0,
                        'all_time_cp': 0,
                        'empire_score': 0,
                        'tier': 'UNRANKED'
                    }
                )
            except Exception:
                # If OrganizationRanking doesn't exist or is created by signal, ignore
                pass
        
        return org.id
    
    @staticmethod
    def get_organization(
        org_id: Optional[int] = None,
        org_slug: Optional[str] = None
    ) -> OrganizationInfo:
        """
        Retrieve organization metadata for display.
        
        Supports lookup by ID or slug (exactly one required).
        
        Args:
            org_id: Organization primary key (optional)
            org_slug: Organization URL slug (optional)
        
        Returns:
            OrganizationInfo DTO with all display fields
        
        Raises:
            ValidationError: If both or neither org_id and org_slug provided
            NotFoundError: If organization does not exist (error_code='ORG_NOT_FOUND')
        
        Performance Notes:
            - Target: <50ms (p95), ≤1-2 queries
            - Uses select_related('ceo') to prevent N+1
            - team_count computed via annotate() (efficient)
        
        Example:
            org = OrganizationService.get_organization(org_id=42)
            template_context['org_name'] = org.name
        """
        from django.db.models import Count, Q
        from apps.organizations.models import Organization
        
        # Validation: Exactly one identifier required
        if (org_id is None and org_slug is None) or (org_id is not None and org_slug is not None):
            raise ValidationError(
                message="Exactly one of org_id or org_slug must be provided",
                error_code="INVALID_LOOKUP_PARAMS",
                details={"org_id_provided": org_id is not None, "org_slug_provided": org_slug is not None}
            )
        
        # Build lookup query (1 query with select_related + annotate)
        try:
            lookup = Q(id=org_id) if org_id is not None else Q(slug=org_slug)
            org = (
                Organization.objects
                .select_related('ceo')  # Prevent N+1 for CEO username
                .annotate(
                    total_team_count=Count(
                        'teams',
                        filter=Q(teams__status='ACTIVE', teams__is_temporary=False)
                    )
                )
                .get(lookup)
            )
        except Organization.DoesNotExist:
            identifier = f"id={org_id}" if org_id is not None else f"slug={org_slug}"
            raise NotFoundError(
                message=f"Organization not found: {identifier}",
                resource_type="Organization",
                resource_id=org_id or org_slug
            )
        
        # Build DTO (all metadata in memory, no additional queries)
        return OrganizationInfo(
            organization_id=org.id,
            name=org.name,
            slug=org.slug,
            logo_url=org.logo.url if org.logo else None,
            badge_url=org.badge.url if org.badge else None,
            is_verified=org.is_verified,
            ceo_user_id=org.ceo.id,
            ceo_username=org.ceo.username,
            team_count=org.total_team_count,
            created_date=org.created_at.isoformat()
        )
    
    @staticmethod
    def update_organization(
        organization_id: int,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        website: Optional[str] = None,
        twitter: Optional[str] = None,
        logo: Optional[Any] = None,
        banner: Optional[Any] = None,
        enforce_brand: Optional[bool] = None,
        revenue_split_config: Optional[Dict[str, float]] = None
    ) -> None:
        """
        Update organization profile fields.
        
        Only provided fields are updated (omitted fields unchanged).
        
        Args:
            organization_id: Organization primary key
            name: New organization name (optional)
            description: New bio/mission statement (optional)
            website: New website URL (optional)
            twitter: New Twitter handle (optional)
            logo: New logo file (optional)
            banner: New banner file (optional)
            enforce_brand: Force teams to use org logo (optional)
            revenue_split_config: Prize distribution percentages (optional)
        
        Raises:
            NotFoundError: If organization_id does not exist
            ValidationError: If any field value is invalid
            ConflictError: If new name already exists
        
        Performance Notes:
            - Target: <100ms (p95), ≤3 queries
            - Only updates provided fields (no full model reload)
            - Image uploads may take longer (file processing async)
        
        Example:
            OrganizationService.update_organization(
                organization_id=42,
                description="Updated mission statement",
                enforce_brand=True
            )
        """
        raise NotImplementedError("Business logic will be implemented in P2-T2+")
    
    # ========================================================================
    # MEMBERSHIP MANAGEMENT
    # ========================================================================
    
    @staticmethod
    def add_member(
        organization_id: int,
        *,
        user_id: int,
        role: str,
        added_by_user_id: int
    ) -> None:
        """
        Add a user to organization with specified role.
        
        Roles:
        - CEO: Full control (auto-assigned at creation, cannot add manually)
        - ADMIN: Can add/remove members, assign roles
        - MANAGER: Can manage teams, register tournaments
        - ANALYST: Read-only access to org data
        - VIEWER: Read-only access to public org info
        
        Args:
            organization_id: Organization primary key
            user_id: User to add as member
            role: Organization role (ADMIN, MANAGER, ANALYST, VIEWER)
            added_by_user_id: User performing the addition (for audit log)
        
        Raises:
            NotFoundError: If organization_id or user_id does not exist
            ValidationError: If role is invalid or CEO role specified
            ConflictError: If user already member of this organization
            PermissionDeniedError: If added_by_user_id lacks permission
        
        Performance Notes:
            - Target: <100ms (p95), ≤5 queries
            - Permission check queries organization membership (indexed)
            - Creates TeamActivityLog entry for audit (1 additional query)
        
        Example:
            OrganizationService.add_member(
                organization_id=42,
                user_id=123,
                role='MANAGER',
                added_by_user_id=request.user.id
            )
        """
        raise NotImplementedError("Business logic will be implemented in P2-T2+")
    
    @staticmethod
    def remove_member(
        organization_id: int,
        *,
        user_id: int,
        removed_by_user_id: int
    ) -> None:
        """
        Remove a user from organization membership.
        
        Args:
            organization_id: Organization primary key
            user_id: User to remove from organization
            removed_by_user_id: User performing the removal (for audit log)
        
        Raises:
            NotFoundError: If organization_id or user_id does not exist
            ValidationError: If attempting to remove CEO
            PermissionDeniedError: If removed_by_user_id lacks permission
        
        Performance Notes:
            - Target: <100ms (p95), ≤5 queries
            - Permission check queries organization membership
            - Soft-delete (sets status=REMOVED, preserves history)
        
        Business Rules:
            - Cannot remove CEO (must transfer ownership first)
            - Removed members lose access to all org teams
            - Membership record preserved for audit trail
        
        Example:
            OrganizationService.remove_member(
                organization_id=42,
                user_id=123,
                removed_by_user_id=request.user.id
            )
        """
        raise NotImplementedError("Business logic will be implemented in P2-T2+")
    
    @staticmethod
    def transfer_ownership(
        organization_id: int,
        *,
        new_ceo_user_id: int,
        current_ceo_user_id: int
    ) -> None:
        """
        Transfer organization ownership (CEO role) to another user.
        
        Args:
            organization_id: Organization primary key
            new_ceo_user_id: User to become new CEO
            current_ceo_user_id: Current CEO (for verification)
        
        Raises:
            NotFoundError: If organization_id or new_ceo_user_id does not exist
            ValidationError: If new_ceo_user_id is already CEO
            PermissionDeniedError: If current_ceo_user_id is not actual CEO
        
        Performance Notes:
            - Target: <100ms (p95), ≤5 queries
            - Updates organization.ceo field
            - Updates OrganizationMembership roles (old CEO → ADMIN, new CEO assigned)
        
        Business Rules:
            - Only current CEO can transfer ownership
            - New CEO must be existing organization member (or added automatically)
            - Previous CEO becomes ADMIN (not removed)
        
        Example:
            OrganizationService.transfer_ownership(
                organization_id=42,
                new_ceo_user_id=456,
                current_ceo_user_id=request.user.id
            )
        """
        raise NotImplementedError("Business logic will be implemented in P2-T2+")
    
    # ========================================================================
    # TEAM MANAGEMENT
    # ========================================================================
    
    @staticmethod
    def list_organization_teams(
        organization_id: int,
        *,
        status: str = "ACTIVE"
    ) -> List[int]:
        """
        Retrieve all team IDs owned by organization.
        
        Args:
            organization_id: Organization primary key
            status: Team status filter (ACTIVE, DELETED, SUSPENDED, DISBANDED, ALL)
        
        Returns:
            List of team IDs (use TeamService.get_team_identity() for details)
        
        Raises:
            NotFoundError: If organization_id does not exist
            ValidationError: If status is invalid
        
        Performance Notes:
            - Target: <50ms (p95), ≤2 queries
            - Returns IDs only (consumers fetch details as needed)
            - Filtered by status (indexed query)
        
        Example:
            team_ids = OrganizationService.list_organization_teams(org_id=42)
            teams = [TeamService.get_team_identity(tid) for tid in team_ids]
        """
        raise NotImplementedError("Business logic will be implemented in P2-T2+")
    
    @staticmethod
    def get_organization_members(
        organization_id: int,
        *,
        role: Optional[str] = None
    ) -> List[OrganizationMember]:
        """
        Retrieve organization membership roster.
        
        Args:
            organization_id: Organization primary key
            role: Filter by role (CEO, ADMIN, MANAGER, ANALYST, VIEWER) or None for all
        
        Returns:
            List of OrganizationMember DTOs sorted by role hierarchy
        
        Raises:
            NotFoundError: If organization_id does not exist
            ValidationError: If role is invalid
        
        Performance Notes:
            - Target: <100ms (p95), ≤3 queries
            - Uses select_related('user') to prevent N+1
            - Sorted by role hierarchy then join date
        
        Example:
            members = OrganizationService.get_organization_members(org_id=42)
            for member in members:
                print(f"{member.username} ({member.role})")
        """
        from apps.organizations.models import Organization, OrganizationMembership
        
        # Verify organization exists
        if not Organization.objects.filter(id=organization_id).exists():
            raise NotFoundError(
                message=f"Organization with ID {organization_id} not found",
                resource_type="Organization",
                resource_id=organization_id
            )
        
        # Validate role filter if provided
        valid_roles = ['CEO', 'MANAGER', 'SCOUT', 'ANALYST']
        if role and role not in valid_roles:
            raise ValidationError(
                message=f"Invalid role filter: {role}",
                error_code="INVALID_ROLE",
                details={"role": role, "valid_roles": valid_roles}
            )
        
        # Build query (1-2 queries with select_related)
        queryset = (
            OrganizationMembership.objects
            .filter(organization_id=organization_id)
            .select_related('user')  # Prevent N+1
            .order_by('joined_at')
        )
        
        if role:
            queryset = queryset.filter(role=role)
        
        # Role hierarchy for sorting (CEO first, then managers, etc.)
        role_order = {'CEO': 1, 'MANAGER': 2, 'SCOUT': 3, 'ANALYST': 4}
        
        # Build DTOs
        members = []
        for membership in queryset:
            member = OrganizationMember(
                user_id=membership.user.id,
                username=membership.user.username,
                display_name=getattr(membership.user, 'display_name', membership.user.username),
                role=membership.role,
                permissions=list(membership.permissions.keys()) if membership.permissions else [],
                joined_date=membership.joined_at.isoformat()
            )
            members.append(member)
        
        # Sort by role hierarchy, then by join date
        members.sort(key=lambda m: (role_order.get(m.role, 99), m.joined_date))
        
        return members
    
    # ========================================================================
    # ORGANIZATION MANAGEMENT (P3-T5)
    # ========================================================================
    
    @staticmethod
    def get_organization_detail(
        *,
        org_id: Optional[int] = None,
        org_slug: Optional[str] = None,
        include_members: bool = True,
        include_teams: bool = True
    ) -> Dict[str, Any]:
        """
        Get complete organization details with members and teams.
        
        Args:
            org_id: Organization primary key (optional)
            org_slug: Organization URL slug (optional)
            include_members: Include member list (default: True)
            include_teams: Include team list (default: True)
        
        Returns:
            Dict with org info, members, and teams
        
        Raises:
            ValidationError: If both or neither identifiers provided
            NotFoundError: If organization does not exist
        
        Performance Notes:
            - Target: <100ms (p95), ≤5 queries
            - Uses select_related/prefetch_related to prevent N+1
        
        Example:
            data = OrganizationService.get_organization_detail(org_slug='syntax')
            # Returns: {'org': {...}, 'members': [...], 'teams': [...]}
        """
        from django.db.models import Count, Q, Prefetch
        from apps.organizations.models import Organization, OrganizationMembership, Team
        
        # Validation: Exactly one identifier required
        if (org_id is None and org_slug is None) or (org_id is not None and org_slug is not None):
            raise ValidationError(
                message="Exactly one of org_id or org_slug must be provided",
                error_code="INVALID_LOOKUP_PARAMS",
                details={"org_id_provided": org_id is not None, "org_slug_provided": org_slug is not None}
            )
        
        # Build base query
        lookup = Q(id=org_id) if org_id is not None else Q(slug=org_slug)
        queryset = Organization.objects.select_related('ceo')
        
        # Optimize member/team loading with prefetch
        if include_members:
            queryset = queryset.prefetch_related(
                Prefetch(
                    'staff_memberships',
                    queryset=OrganizationMembership.objects.select_related('user').order_by('joined_at')
                )
            )
        
        if include_teams:
            queryset = queryset.prefetch_related(
                Prefetch(
                    'teams',
                    queryset=(
                        Team.objects
                        .filter(status='ACTIVE', is_temporary=False)
                        .annotate(active_member_count=Count(
                            'vnext_memberships',
                            filter=Q(vnext_memberships__status='ACTIVE'),
                        ))
                    )
                )
            )
        
        # Execute query
        try:
            org = queryset.get(lookup)
        except Organization.DoesNotExist:
            identifier = f"id={org_id}" if org_id is not None else f"slug={org_slug}"
            raise NotFoundError(
                message=f"Organization not found: {identifier}",
                resource_type="Organization",
                resource_id=org_id or org_slug
            )
        
        # Build response data
        result = {
            'org': {
                'id': org.id,
                'name': org.name,
                'slug': org.slug,
                'logo_url': org.logo.url if org.logo else None,
                'banner_url': org.banner.url if org.banner else None,
                'is_verified': org.is_verified,
                'ceo_id': org.ceo.id,
                'ceo_username': org.ceo.username,
                'description': org.description or '',
                'website': org.website or '',
                'twitter': org.twitter or '',
                'primary_color': getattr(org, 'primary_color', '#667eea'),
                'tagline': getattr(org, 'tagline', ''),
                'created_at': org.created_at.isoformat(),
            },
            'members': [],
            'teams': []
        }
        
        # Add members if requested
        if include_members:
            role_order = {'CEO': 1, 'MANAGER': 2, 'SCOUT': 3, 'ANALYST': 4}
            members_list = list(org.staff_memberships.all())
            members_list.sort(key=lambda m: (role_order.get(m.role, 99), m.joined_at))
            
            result['members'] = [{
                'id': m.id,
                'user_id': m.user.id,
                'username': m.user.username,
                'display_name': getattr(m.user, 'display_name', m.user.username),
                'role': m.role,
                'permissions': list(m.permissions.keys()) if m.permissions else [],
                'joined_at': m.joined_at.isoformat(),
                'status': 'active'
            } for m in members_list]
        
        # Add teams if requested
        if include_teams:
            result['teams'] = [{
                'id': t.id,
                'name': t.name,
                'slug': t.slug,
                'tag': t.tag,
                'game_name': t.game_obj.name if t.game_obj else 'Unknown',
                'game_slug': t.game_obj.slug if t.game_obj else '',
                'region': t.region,
                'status': t.status,
                'member_count': getattr(t, 'active_member_count', 0),
                'created_at': t.created_at.isoformat()
            } for t in org.teams.all()]
        
        return result
    
    @staticmethod
    def add_organization_member(
        *,
        organization_id: int,
        user_id: int,
        role: str,
        added_by_user_id: int
    ) -> int:
        """
        Add a new member to an organization.
        
        Args:
            organization_id: Organization primary key
            user_id: User to add as member
            role: Organization role (MANAGER, SCOUT, ANALYST)
            added_by_user_id: User performing the action (permission check)
        
        Returns:
            New membership ID
        
        Raises:
            NotFoundError: If organization or user not found
            PermissionDeniedError: If added_by_user lacks permission
            ValidationError: If role invalid or user already member
            ConflictError: If user already a member
        
        Performance Notes:
            - Target: <100ms (p95), ≤5 queries
            - Uses transaction.atomic for safety
        
        Example:
            membership_id = OrganizationService.add_organization_member(
                organization_id=42,
                user_id=123,
                role='MANAGER',
                added_by_user_id=1  # CEO
            )
        """
        from django.db import transaction
        from django.contrib.auth import get_user_model
        from apps.organizations.models import Organization, OrganizationMembership
        
        User = get_user_model()
        
        # Validate role
        valid_roles = ['MANAGER', 'SCOUT', 'ANALYST']
        if role not in valid_roles:
            raise ValidationError(
                message=f"Invalid role: {role}. Must be one of: {valid_roles}",
                error_code="INVALID_ROLE",
                details={"role": role, "valid_roles": valid_roles}
            )
        
        with transaction.atomic():
            # Verify organization exists
            try:
                org = Organization.objects.select_for_update().get(id=organization_id)
            except Organization.DoesNotExist:
                raise NotFoundError(
                    message=f"Organization with ID {organization_id} not found",
                    resource_type="Organization",
                    resource_id=organization_id
                )
            
            # Permission check: CEO or MANAGER can add members
            added_by_membership = OrganizationService._acting_membership(org, added_by_user_id)
            
            if not added_by_membership or added_by_membership.role not in ['CEO', 'MANAGER']:
                raise PermissionDeniedError(
                    message="Only CEO or Managers can add organization members",
                    error_code="INSUFFICIENT_PERMISSIONS",
                    details={"required_role": "CEO or MANAGER"}
                )
            if role == 'MANAGER' and added_by_membership.role != 'CEO':
                raise PermissionDeniedError(
                    message="Only the owner can add managers",
                    error_code="CANNOT_ADD_MANAGER",
                    details={"required_role": "CEO"}
                )
            
            # Verify user exists (accepts an id or a username)
            try:
                user = User.objects.get(id=user_id) if str(user_id).isdigit() else User.objects.get(username__iexact=str(user_id).strip().lstrip('@'))
            except User.DoesNotExist:
                raise NotFoundError(
                    message=f"User with ID {user_id} not found",
                    error_code="USER_NOT_FOUND",
                    details={"user_id": user_id}
                )
            
            # Check if user already member
            if OrganizationMembership.objects.filter(organization_id=organization_id, user_id=user.id).exists():
                raise ConflictError(
                    message=f"User {user.username} is already a member of this organization",
                    error_code="ALREADY_MEMBER",
                    details={"user_id": user.id, "username": user.username}
                )
            
            # Create membership
            membership = OrganizationMembership.objects.create(
                organization=org,
                user=user,
                role=role,
                permissions={}
            )
            from apps.organizations.models.org_activity import OrganizationActivity
            OrganizationActivity.record(org, added_by_user_id, 'staff_added', f"Added {user.username} as {role.title()}")

            return membership.id
    
    @staticmethod
    def update_member_role(
        *,
        organization_id: int,
        membership_id: int,
        new_role: str,
        updated_by_user_id: int
    ) -> None:
        """
        Update an organization member's role.
        
        Args:
            organization_id: Organization the membership must belong to
            membership_id: OrganizationMembership primary key
            new_role: New role (MANAGER, SCOUT, ANALYST)
            updated_by_user_id: User performing the action (permission check)
        
        Raises:
            NotFoundError: If membership not found
            PermissionDeniedError: If updater lacks permission or trying to demote CEO
            ValidationError: If new_role invalid
        
        Performance Notes:
            - Target: <100ms (p95), ≤3 queries
            - Uses transaction.atomic for safety
        
        Business Rules:
            - CEO cannot be demoted (only platform admins can change CEO)
            - Only CEO or Managers can change roles
            - Managers cannot demote other Managers (only CEO can)
        
        Example:
            OrganizationService.update_member_role(
                organization_id=42,
                membership_id=123,
                new_role='SCOUT',
                updated_by_user_id=1  # CEO
            )
        """
        from django.db import transaction
        from apps.organizations.models import OrganizationMembership
        
        # Validate new role
        valid_roles = ['MANAGER', 'SCOUT', 'ANALYST']
        if new_role not in valid_roles:
            raise ValidationError(
                message=f"Invalid role: {new_role}. Must be one of: {valid_roles}",
                error_code="INVALID_ROLE",
                details={"new_role": new_role, "valid_roles": valid_roles}
            )
        
        with transaction.atomic():
            # Get membership being modified
            try:
                membership = OrganizationMembership.objects.select_for_update().select_related('organization').get(
                    id=membership_id, organization_id=organization_id,
                )
            except OrganizationMembership.DoesNotExist:
                raise NotFoundError(
                    message=f"Membership with ID {membership_id} not found",
                    error_code="MEMBERSHIP_NOT_FOUND",
                    details={"membership_id": membership_id}
                )
            
            # HARD RULE: Cannot change CEO role
            if membership.role == 'CEO':
                raise PermissionDeniedError(
                    message="Cannot change CEO role. Contact platform administrators.",
                    error_code="CANNOT_CHANGE_CEO",
                    details={"membership_id": membership_id}
                )
            
            # Get updater's membership
            updater_membership = OrganizationService._acting_membership(membership.organization, updated_by_user_id)
            
            if not updater_membership:
                raise PermissionDeniedError(
                    message="You are not a member of this organization",
                    error_code="NOT_ORGANIZATION_MEMBER",
                    details={"user_id": updated_by_user_id}
                )
            
            # Permission check: Only CEO or Managers can change roles
            if updater_membership.role not in ['CEO', 'MANAGER']:
                raise PermissionDeniedError(
                    message="Only CEO or Managers can change member roles",
                    error_code="INSUFFICIENT_PERMISSIONS",
                    details={"required_role": "CEO or MANAGER"}
                )
            
            # BUSINESS RULE: Managers can't change other Manager roles (only CEO can)
            if (membership.role == 'MANAGER' or new_role == 'MANAGER') and updater_membership.role != 'CEO':
                raise PermissionDeniedError(
                    message="Only the CEO can change Manager roles",
                    error_code="CANNOT_CHANGE_MANAGER_ROLE",
                    details={"required_role": "CEO"}
                )
            
            # Update role
            membership.role = new_role
            membership.save(update_fields=['role'])
            from apps.organizations.models.org_activity import OrganizationActivity
            OrganizationActivity.record(membership.organization, updated_by_user_id, 'staff_role',
                                        f"Changed {membership.user.username} to {new_role.title()}")
    
    @staticmethod
    def remove_organization_member(
        *,
        organization_id: int,
        membership_id: int,
        removed_by_user_id: int
    ) -> None:
        """
        Remove a member from an organization.
        
        Args:
            organization_id: Organization the membership must belong to
            membership_id: OrganizationMembership primary key
            removed_by_user_id: User performing the action (permission check)
        
        Raises:
            NotFoundError: If membership not found
            PermissionDeniedError: If remover lacks permission or trying to remove CEO
        
        Performance Notes:
            - Target: <100ms (p95), ≤3 queries
            - Uses transaction.atomic for safety
        
        Business Rules:
            - CEO cannot be removed (only platform admins)
            - Only CEO or Managers can remove members
            - Managers cannot remove other Managers (only CEO can)
        
        Example:
            OrganizationService.remove_organization_member(
                organization_id=42,
                membership_id=123,
                removed_by_user_id=1  # CEO
            )
        """
        from django.db import transaction
        from apps.organizations.models import OrganizationMembership
        
        with transaction.atomic():
            # Get membership being removed
            try:
                membership = OrganizationMembership.objects.select_for_update().select_related('organization').get(
                    id=membership_id, organization_id=organization_id,
                )
            except OrganizationMembership.DoesNotExist:
                raise NotFoundError(
                    message=f"Membership with ID {membership_id} not found",
                    error_code="MEMBERSHIP_NOT_FOUND",
                    details={"membership_id": membership_id}
                )
            
            # HARD RULE: Cannot remove CEO
            if membership.role == 'CEO':
                raise PermissionDeniedError(
                    message="Cannot remove CEO. Contact platform administrators.",
                    error_code="CANNOT_REMOVE_CEO",
                    details={"membership_id": membership_id}
                )
            
            # Get remover's membership
            remover_membership = OrganizationService._acting_membership(membership.organization, removed_by_user_id)
            
            if not remover_membership:
                raise PermissionDeniedError(
                    message="You are not a member of this organization",
                    error_code="NOT_ORGANIZATION_MEMBER",
                    details={"user_id": removed_by_user_id}
                )
            
            # Permission check: Only CEO or Managers can remove members
            if remover_membership.role not in ['CEO', 'MANAGER']:
                raise PermissionDeniedError(
                    message="Only CEO or Managers can remove members",
                    error_code="INSUFFICIENT_PERMISSIONS",
                    details={"required_role": "CEO or MANAGER"}
                )
            
            # BUSINESS RULE: Managers can't remove other Managers (only CEO can)
            if membership.role == 'MANAGER' and remover_membership.role != 'CEO':
                raise PermissionDeniedError(
                    message="Only the CEO can remove Managers",
                    error_code="CANNOT_REMOVE_MANAGER",
                    details={"required_role": "CEO"}
                )
            
            # Delete membership
            username = membership.user.username
            membership.delete()
            from apps.organizations.models.org_activity import OrganizationActivity
            OrganizationActivity.record(membership.organization, removed_by_user_id, 'staff_removed', f"Removed {username} from staff")
    
    @staticmethod
    def _acting_membership(organization, user_id):
        """Staff row of the acting user; the org owner counts as CEO even without one."""
        from types import SimpleNamespace
        from apps.organizations.models import OrganizationMembership
        if organization.ceo_id == user_id:
            return SimpleNamespace(role='CEO')
        return OrganizationMembership.objects.filter(organization=organization, user_id=user_id).first()

    @staticmethod
    def request_verification(*, organization_id: int, user_id: int, note: str) -> None:
        """Record a verification request; staff review it in the admin."""
        from django.utils import timezone
        from apps.organizations.models import Organization
        from apps.organizations.models.organization_profile import OrganizationProfile
        org = Organization.objects.get(id=organization_id)
        acting = OrganizationService._acting_membership(org, user_id)
        if not acting or acting.role not in ('CEO', 'MANAGER'):
            raise PermissionDeniedError(message="Only the CEO or a manager can request verification",
                                        error_code="INSUFFICIENT_PERMISSIONS")
        if org.is_verified:
            raise ValidationError(message="This organization is already verified", error_code="ALREADY_VERIFIED")
        note = (note or '').strip()
        if len(note) < 20 or len(note) > 1000:
            raise ValidationError(message="Tell us a little more (20 to 1000 characters)", error_code="INVALID_FIELD",
                                  details={"field": "verification_note"})
        profile, _ = OrganizationProfile.objects.get_or_create(organization=org)
        profile.verification_note = note
        profile.verification_requested_at = timezone.now()
        profile.save(update_fields=['verification_note', 'verification_requested_at', 'updated_at'])
        from apps.organizations.models.org_activity import OrganizationActivity
        OrganizationActivity.record(org, user_id, 'verification', "Requested verification")

    @staticmethod
    def transfer_ownership(*, organization_id: int, user_id: int, membership_id: int, confirm_name: str) -> str:
        """Hand the organization to an existing staff member; the old owner stays on as a manager."""
        from django.db import transaction
        from apps.organizations.models import Organization, OrganizationMembership
        with transaction.atomic():
            org = Organization.objects.select_for_update().get(id=organization_id)
            if org.ceo_id != user_id:
                raise PermissionDeniedError(message="Only the owner can transfer the organization",
                                            error_code="OWNER_ONLY")
            if (confirm_name or '').strip() != org.name:
                raise ValidationError(message="Type the organization name exactly to confirm",
                                      error_code="CONFIRM_MISMATCH")
            try:
                target = OrganizationMembership.objects.select_for_update().select_related('user').get(
                    id=membership_id, organization=org)
            except OrganizationMembership.DoesNotExist:
                raise NotFoundError(message="Pick someone from your staff list", error_code="MEMBERSHIP_NOT_FOUND")
            if target.user_id == user_id:
                raise ValidationError(message="You already own this organization", error_code="ALREADY_OWNER")
            OrganizationMembership.objects.filter(organization=org, role='CEO').exclude(id=target.id).update(role='MANAGER')
            OrganizationMembership.objects.get_or_create(organization=org, user_id=user_id, defaults={'role': 'MANAGER', 'permissions': {}})
            target.role = 'CEO'
            target.save(update_fields=['role'])
            org.ceo_id = target.user_id
            org.save(update_fields=['ceo', 'updated_at'])
            from apps.organizations.models.org_activity import OrganizationActivity
            OrganizationActivity.record(org, user_id, 'transfer', f"Transferred ownership to {target.user.username}")
            return target.user.username

    RESERVED_ORG_SLUGS = {'create', 'new', 'edit', 'settings', 'hub', 'api', 'admin', 'directory', 'teams'}

    @staticmethod
    def _clean_slug(slug: str) -> str:
        import re
        slug = (slug or '').strip().lower()
        if not re.match(r'^[a-z0-9](?:[a-z0-9-]{1,48}[a-z0-9])$', slug) or '--' in slug:
            message = "Use 3 to 50 lowercase letters, numbers and single hyphens"
            raise ValidationError(message=message, safe_message=message, error_code="INVALID_FIELD", details={"field": "slug"})
        if slug in OrganizationService.RESERVED_ORG_SLUGS:
            raise ValidationError(message="That address is reserved", safe_message="That address is reserved",
                                  error_code="INVALID_FIELD", details={"field": "slug"})
        return slug

    @staticmethod
    def _slug_taken(slug: str, exclude=None) -> bool:
        """In use now, or still redirecting to an organization that moved."""
        from apps.organizations.models import Organization
        from apps.organizations.models.organization_profile import OrganizationProfile
        old = OrganizationProfile.objects.filter(previous_slug=slug)
        return Organization.objects.filter(slug=slug).exists() or \
            (old.exclude(organization=exclude) if exclude else old).exists()

    @staticmethod
    def change_slug(*, organization_id: int, user_id: int, new_slug: str) -> str:
        """Change the page address once per 30 days; the old address keeps redirecting."""
        from datetime import timedelta
        from django.db import transaction
        from django.utils import timezone
        from apps.organizations.models import Organization
        from apps.organizations.models.organization_profile import OrganizationProfile
        from apps.organizations.models.org_activity import OrganizationActivity
        new_slug = OrganizationService._clean_slug(new_slug)
        with transaction.atomic():
            org = Organization.objects.select_for_update().get(id=organization_id)
            if org.ceo_id != user_id:
                raise PermissionDeniedError(message="Only the owner can change the page address", error_code="OWNER_ONLY")
            if new_slug == org.slug:
                raise ValidationError(message="That's already your address", error_code="INVALID_FIELD", details={"field": "slug"})
            if OrganizationService._slug_taken(new_slug, exclude=org):
                raise ValidationError(message="That address is taken", error_code="INVALID_FIELD", details={"field": "slug"})
            profile, _ = OrganizationProfile.objects.get_or_create(organization=org)
            if profile.slug_changed_at and profile.slug_changed_at > timezone.now() - timedelta(days=30):
                next_date = (profile.slug_changed_at + timedelta(days=30)).date().isoformat()
                raise ValidationError(message=f"You can change the address again on {next_date}",
                                      error_code="SLUG_COOLDOWN", details={"field": "slug"})
            old = org.slug
            org.slug = new_slug
            org.save(update_fields=['slug', 'updated_at'])
            profile.previous_slug = old
            profile.slug_changed_at = timezone.now()
            profile.save(update_fields=['previous_slug', 'slug_changed_at', 'updated_at'])
            OrganizationActivity.record(org, user_id, 'slug', f"Changed page address from /orgs/{old}/ to /orgs/{new_slug}/")
            return new_slug

    @staticmethod
    def delete_organization(*, organization_id: int, user_id: int, confirm_name: str) -> None:
        """Delete an organization that no longer owns any team."""
        from django.db import transaction
        from apps.organizations.models import Organization, Team
        with transaction.atomic():
            org = Organization.objects.select_for_update().get(id=organization_id)
            if org.ceo_id != user_id:
                raise PermissionDeniedError(message="Only the owner can delete the organization", error_code="OWNER_ONLY")
            if (confirm_name or '').strip() != org.name:
                raise ValidationError(message="Type the organization name exactly to confirm", error_code="CONFIRM_MISMATCH")
            # Any team, even disbanded, keeps its history linked here, so it must be moved out first.
            if Team.objects.filter(organization=org).exists():
                raise ValidationError(message="Move or disband every team before deleting the organization",
                                      error_code="HAS_TEAMS")
            org.delete()

    @staticmethod
    def _clean_settings_payload(settings: dict) -> dict:
        """Validate and coerce control-plane fields; unknown keys pass through untouched."""
        import re
        from datetime import date
        from django.core.validators import URLValidator, validate_email
        from django.core.exceptions import ValidationError as DjangoValidationError

        def fail(field, message):
            raise ValidationError(message=message, safe_message=message, error_code="INVALID_FIELD", details={"field": field})

        def as_bool(val):
            if isinstance(val, bool):
                return val
            return str(val or '').strip().lower() in {'1', 'true', 'yes', 'on'}

        out = dict(settings)
        for key in list(out):
            if isinstance(out[key], str):
                out[key] = out[key].strip()

        from apps.common.validators import validate_image_upload
        for key in ('logo', 'banner'):
            if out.get(key):
                try:
                    validate_image_upload(out[key])
                except DjangoValidationError as e:
                    fail(key, e.messages[0])
        if 'name' in out:
            if not out['name'] or len(out['name']) > 100:
                fail('name', "Name is required and must be 100 characters or fewer")
        if 'description' in out and len(out['description'] or '') > 2000:
            fail('description', "About must be 2000 characters or fewer")
        url_check = URLValidator(schemes=['http', 'https'])
        for key in ('website', 'discord_link', 'facebook', 'youtube', 'twitch'):
            if out.get(key):
                try:
                    url_check(out[key])
                except DjangoValidationError:
                    fail(key, "Enter a full link starting with https://")
        if out.get('twitter'):
            out['twitter'] = out['twitter'].lstrip('@')
            if not re.match(r'^[A-Za-z0-9_]{1,15}$', out['twitter']):
                fail('twitter', "Enter an X handle like ownlobby")
        if out.get('instagram'):
            out['instagram'] = out['instagram'].lstrip('@')[:100]
        brand_color = out.get('brand_color')
        if brand_color and not re.match(r'^#[0-9a-fA-F]{6}$', str(brand_color)):
            raise ValidationError(
                message="Invalid color format. Must be hex format like #ff5733",
                error_code="INVALID_COLOR_FORMAT",
                details={"brand_color": brand_color}
            )
        if 'tag' in out:
            out['tag'] = (out['tag'] or '').upper()
            if out['tag'] and not re.match(r'^[A-Z0-9]{2,6}$', out['tag']):
                fail('tag', "Tag must be 2 to 6 letters or numbers")
        if 'founded_year' in out:
            if out['founded_year'] in (None, ''):
                out['founded_year'] = None
            else:
                try:
                    year = int(out['founded_year'])
                except (TypeError, ValueError):
                    fail('founded_year', "Enter a year like 2021")
                if not 1990 <= year <= date.today().year:
                    fail('founded_year', f"Year must be between 1990 and {date.today().year}")
                out['founded_year'] = year
        if 'organization_type' in out and out['organization_type'] not in {'club', 'pro', 'guild'}:
            fail('organization_type', "Pick an organization type")
        if 'region_code' in out:
            out['region_code'] = (out['region_code'] or '').upper()
            if not re.match(r'^[A-Z]{2,3}$', out['region_code']):
                fail('region_code', "Pick a country")
        if out.get('business_email'):
            try:
                validate_email(out['business_email'])
            except DjangoValidationError:
                fail('business_email', "Enter a valid email address")
        if 'hq_city' in out and len(out['hq_city'] or '') > 100:
            fail('hq_city', "City must be 100 characters or fewer")
        if 'currency' in out and out['currency'] not in {'BDT', 'USD'}:
            fail('currency', "Currency must be BDT or USD")
        if 'payout_method' in out and out['payout_method'] not in {'mobile', 'bank'}:
            fail('payout_method', "Pick a payout method")
        if 'recruiting_note' in out and len(out['recruiting_note'] or '') > 500:
            fail('recruiting_note', "Keep the recruiting note under 500 characters")
        for key in ('enforce_brand', 'is_recruiting'):
            if key in out:
                out[key] = as_bool(out[key])
        return out

    @staticmethod
    def update_organization_settings(
        *,
        organization_id: int,
        updated_by_user_id: int,
        settings: dict,
    ) -> dict:
        """
        Update organization settings from control plane.

        Accepted settings keys:
                        Organization fields: name, description, website, enforce_brand, logo, banner
            OrganizationProfile fields: discord_link, facebook, instagram, brand_color, currency
            JSON config: org_take (int → saved as revenue_split_config.org_take)

        Note: slug changes excluded for safety (needs dedicated endpoint with cooldown).
                            This endpoint accepts JSON and multipart payloads.

        Returns:
            dict with updated_org_fields and updated_profile_fields lists

        Raises:
            NotFoundError: If organization not found
            PermissionDeniedError: If updater lacks permission
            ValidationError: If field value invalid
        """
        from django.db import transaction
        from apps.organizations.models import Organization, OrganizationMembership
        from apps.organizations.models.organization_profile import OrganizationProfile
        import re

        # Normalize incoming payload values (QueryDict/FormData can yield list values).
        normalized_settings = {}
        for key, value in (settings or {}).items():
            if isinstance(value, (list, tuple)):
                normalized_settings[key] = value[-1] if value else None
            else:
                normalized_settings[key] = value
        settings = normalized_settings

        # Field allowlists
        ORG_FIELDS = {'name', 'description', 'website', 'enforce_brand', 'twitter'}
        ORG_MEDIA_FIELDS = {'logo', 'banner'}
        PROFILE_FIELDS = {
            'discord_link', 'facebook', 'instagram', 'youtube', 'twitch', 'brand_color', 'currency',
            'tag', 'founded_year', 'organization_type', 'hq_city', 'region_code', 'business_email',
            'payout_method', 'is_recruiting', 'recruiting_note',
        }
        settings = OrganizationService._clean_settings_payload(settings)

        with transaction.atomic():
            # Fetch org with lock
            try:
                org = Organization.objects.select_for_update().get(id=organization_id)
            except Organization.DoesNotExist:
                raise NotFoundError(
                    message=f"Organization with ID {organization_id} not found",
                    resource_type="Organization",
                    resource_id=organization_id
                )

            # Permission check: CEO or MANAGER
            updater_membership = OrganizationMembership.objects.filter(
                organization_id=organization_id,
                user_id=updated_by_user_id
            ).first()

            is_org_ceo = org.ceo_id == updated_by_user_id
            if not is_org_ceo and (not updater_membership or updater_membership.role not in ['CEO', 'MANAGER']):
                raise PermissionDeniedError(
                    message="Only CEO or Managers can update organization settings",
                    error_code="INSUFFICIENT_PERMISSIONS",
                    details={"required_role": "CEO or MANAGER"}
                )

            # Update Organization model fields
            updated_org_fields = []
            changed = []  # only fields whose value actually differs, for the activity log
            for field in ORG_FIELDS:
                if field in settings:
                    val = settings[field]
                    if field == 'enforce_brand':
                        if isinstance(val, bool):
                            pass
                        elif isinstance(val, (int, float)):
                            val = bool(val)
                        else:
                            token = str(val or '').strip().lower()
                            if token in {'1', 'true', 'yes', 'on'}:
                                val = True
                            elif token in {'0', 'false', 'no', 'off', ''}:
                                val = False
                            else:
                                val = bool(val)
                    if getattr(org, field) != val:
                        changed.append(field)
                    setattr(org, field, val)
                    updated_org_fields.append(field)

            # Update organization media assets when multipart files are present.
            for field in ORG_MEDIA_FIELDS:
                media_file = settings.get(field)
                if media_file:
                    setattr(org, field, media_file)
                    updated_org_fields.append(field)
                    changed.append(field)

            # Handle revenue split config (JSON)
            if 'org_take' in settings and settings.get('org_take') not in (None, ''):
                try:
                    org_take_raw = int(settings['org_take'])
                except (TypeError, ValueError):
                    raise ValidationError(
                        message="org_take must be an integer between 0 and 100",
                        error_code="INVALID_ORG_TAKE",
                        details={"org_take": settings.get('org_take')},
                    )

                org_take = max(0, min(100, org_take_raw))
                config = org.revenue_split_config or {}
                if config.get('org_take') != org_take:
                    changed.append('revenue_split_config')
                config['org_take'] = org_take
                org.revenue_split_config = config
                updated_org_fields.append('revenue_split_config')

            if 'name' in updated_org_fields and Organization.objects.filter(name__iexact=org.name).exclude(id=org.id).exists():
                raise ValidationError(
                    message="Another organization already uses that name",
                    error_code="NAME_TAKEN",
                    details={"name": org.name},
                )
            if updated_org_fields:
                org.save(update_fields=list(dict.fromkeys(updated_org_fields + ['updated_at'])))

            # Update OrganizationProfile fields
            updated_profile_fields = []
            profile_data = {k: settings[k] for k in PROFILE_FIELDS if k in settings}

            if profile_data:
                profile, _created = OrganizationProfile.objects.get_or_create(
                    organization=org
                )
                for field, val in profile_data.items():
                    try:
                        if getattr(profile, field) != profile._meta.get_field(field).to_python(val):
                            changed.append(field)
                    except Exception:
                        changed.append(field)
                    setattr(profile, field, val)
                    updated_profile_fields.append(field)
                profile.save(update_fields=updated_profile_fields + ['updated_at'])

            if changed:
                labels = {'description': 'about', 'revenue_split_config': 'prize share', 'enforce_brand': 'team logo rule',
                          'discord_link': 'Discord', 'twitter': 'X', 'region_code': 'country', 'hq_city': 'city',
                          'brand_color': 'brand colour', 'is_recruiting': 'recruiting', 'recruiting_note': 'recruiting note',
                          'organization_type': 'type', 'founded_year': 'founded year', 'business_email': 'business email',
                          'payout_method': 'payout method'}
                names = ', '.join(dict.fromkeys(labels.get(f, f.replace('_', ' ')) for f in changed))
                from apps.organizations.models.org_activity import OrganizationActivity
                OrganizationActivity.record(org, updated_by_user_id, 'settings', f"Updated {names}")

        return {
            'updated_org_fields': updated_org_fields,
            'updated_profile_fields': updated_profile_fields,
        }
