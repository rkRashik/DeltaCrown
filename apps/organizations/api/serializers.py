"""
API Serializers for vNext Organization and Team creation.

These serializers validate incoming JSON payloads for organization and team
creation endpoints. They enforce business rules and prepare data for service
layer consumption.

Performance Considerations:
- Serializers perform lightweight validation only (no DB queries)
- Heavy validation deferred to service layer
- All game_id lookups cached at service layer

Security:
- All sensitive fields sanitized
- User-controlled branding fields limited to safe JSON structure
"""

import re
from typing import Any, Dict, Optional
from rest_framework import serializers

HEX_COLOR_RE = re.compile(r'^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$')


def validate_hex_color_value(value: str) -> str:
    if value and not HEX_COLOR_RE.match(value):
        raise serializers.ValidationError("Color must be hex format (e.g., #FF5733 or #F53)")
    return value


class OrganizationBrandingSerializer(serializers.Serializer):
    """
    Organization branding data structure.
    
    Flexible schema allows frontend to add branding fields without
    backend changes. All fields are optional to support gradual rollout.
    """
    logo_url = serializers.URLField(required=False, allow_blank=True, max_length=500)
    banner_url = serializers.URLField(required=False, allow_blank=True, max_length=500)
    primary_color = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=7,
        help_text="Hex color code (e.g., #FF5733)"
    )
    secondary_color = serializers.CharField(required=False, allow_blank=True, max_length=7)
    tagline = serializers.CharField(required=False, allow_blank=True, max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, max_length=500)
    website_url = serializers.URLField(required=False, allow_blank=True, max_length=500)
    
    def validate_primary_color(self, value: str) -> str:
        """Validate hex color format."""
        return validate_hex_color_value(value)
    
    def validate_secondary_color(self, value: str) -> str:
        """Validate hex color format."""
        return validate_hex_color_value(value)


class CreateOrganizationSerializer(serializers.Serializer):
    """
    Serializer for organization creation endpoint.
    
    POST /api/vnext/organizations/create/
    
    Fields:
        name: Organization display name (required, 3-100 chars)
        slug: URL-friendly identifier (optional, auto-generated if missing)
        branding: Optional branding configuration (logo, colors, etc.)
        tag: Short tag shown next to the name (e.g., 'SYN')
        founded_year: Year organization was established
        description: Mission statement / manifesto
        organization_type: club | pro | guild
        hq_city: City base
        hq_address: Full operating address (pro orgs)
        business_email: Official business email (pro orgs)
        trade_license: Trade license / BIN / TIN number
        region_code: ISO country code (e.g., 'BD', 'US')
        discord_link: Discord invite URL
        instagram: Instagram handle or URL
        facebook: Facebook page URL
        youtube: YouTube channel URL
        currency: Primary ledger currency (BDT, USD)
        payout_method: mobile | bank
        brand_color: Hex color code for primary brand color
    
    Validation:
        - Name uniqueness checked at service layer (avoids race conditions)
        - Slug auto-generation handled by OrganizationService
        - Branding structure validated but values sanitized at service layer
    
    Example Payload:
        {
            "name": "Team Liquid",
            "slug": "team-liquid",
            "organization_type": "pro",
            "region_code": "US",
            "brand_color": "#0A4D92",
            "branding": {
                "logo_url": "https://cdn.example.com/logo.png",
                "primary_color": "#0A4D92"
            }
        }
    """
    # Step 1: Identity
    name = serializers.CharField(
        required=True,
        min_length=3,
        max_length=100,
        help_text="Organization display name"
    )
    slug = serializers.SlugField(
        required=False,
        allow_blank=True,
        max_length=50,
        help_text="URL-friendly identifier (auto-generated if omitted)"
    )
    tag = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=6,
        help_text="Short tag shown next to the name (e.g., SYN)"
    )
    founded_year = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1900,
        max_value=2100,
        help_text="Year organization was established"
    )
    description = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
        help_text="About the organization"
    )
    
    # Step 2: Operations
    organization_type = serializers.ChoiceField(
        required=False,
        choices=['club', 'pro', 'guild'],
        help_text="Organization classification"
    )
    hq_city = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text="City where organization is based"
    )
    hq_address = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=500,
        help_text="Full HQ address (for Pro orgs)"
    )
    business_email = serializers.EmailField(
        required=False,
        allow_blank=True,
        help_text="Official business email (for Pro orgs)"
    )
    trade_license = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text="Trade license / BIN / TIN number"
    )
    region_code = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=3,
        help_text="ISO country code (e.g., BD, US, SG)"
    )
    discord_link = serializers.URLField(
        required=False,
        allow_blank=True,
        max_length=500,
        help_text="Discord community invite link"
    )
    instagram = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text="Instagram handle or URL"
    )
    facebook = serializers.URLField(
        required=False,
        allow_blank=True,
        max_length=500,
        help_text="Facebook page URL"
    )
    youtube = serializers.URLField(
        required=False,
        allow_blank=True,
        max_length=500,
        help_text="YouTube channel URL"
    )
    
    # Step 3: Treasury
    currency = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=3,
        help_text="Primary ledger currency (BDT, USD, etc.)"
    )
    payout_method = serializers.ChoiceField(
        required=False,
        choices=['mobile', 'bank'],
        help_text="Primary payout method"
    )
    
    # Step 4: Branding
    brand_color = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=7,
        help_text="Primary brand color hex code (e.g., #FFD700)"
    )
    branding = OrganizationBrandingSerializer(required=False, allow_null=True)
    
    def validate_name(self, value: str) -> str:
        """Validate organization name."""
        # Strip whitespace
        value = value.strip()
        
        # Check for prohibited patterns
        if value.lower() in ['admin', 'api', 'vnext', 'system']:
            raise serializers.ValidationError(
                "This organization name is reserved.",
                code="reserved_name"
            )
        
        return value
    
    def validate_slug(self, value: Optional[str]) -> Optional[str]:
        """Validate slug format."""
        if value:
            value = value.strip().lower()
            
            # Check for prohibited patterns
            if value in ['admin', 'api', 'vnext', 'system', 'create', 'new']:
                raise serializers.ValidationError(
                    "This slug is reserved.",
                    code="reserved_slug"
                )
        
        return value
    
    def validate_brand_color(self, value: str) -> str:
        """Validate hex color format."""
        if value and not value.startswith('#'):
            raise serializers.ValidationError("Color must be hex format (e.g., #FF5733)")
        return value


class TeamBrandingSerializer(serializers.Serializer):
    """
    Team branding data structure.
    
    Inherits from organization branding if team is org-owned, but can
    override individual fields.
    """
    logo_url = serializers.URLField(required=False, allow_blank=True, max_length=500)
    banner_url = serializers.URLField(required=False, allow_blank=True, max_length=500)
    primary_color = serializers.CharField(required=False, allow_blank=True, max_length=7)
    accent_color = serializers.CharField(required=False, allow_blank=True, max_length=7)
    tagline = serializers.CharField(required=False, allow_blank=True, max_length=200)
    
    def validate_primary_color(self, value: str) -> str:
        """Validate hex color format."""
        return validate_hex_color_value(value)
    
    def validate_accent_color(self, value: str) -> str:
        """Validate hex color format."""
        return validate_hex_color_value(value)


class CreateTeamSerializer(serializers.Serializer):
    """
    Serializer for team creation endpoint.
    
    POST /api/vnext/teams/create/
    
    Fields:
        name: Team display name (required, 3-50 chars)
        game_id: Integer ID of game from legacy games table (required)
        organization_id: If provided, creates org-owned team (optional)
        region: Geographic region code (optional, e.g., "NA", "EU", "APAC")
        branding: Optional branding configuration
    
    Validation:
        - game_id existence checked at service layer (avoids extra query here)
        - organization_id existence + permissions checked at view layer
        - Org-owned teams require CEO/manager permission (checked in view)
        - Independent teams automatically set creator as owner
    
    Example Payload (Independent Team):
        {
            "name": "Cloud9 Blue",
            "game_id": 1,
            "region": "NA",
            "branding": {
                "logo_url": "https://cdn.example.com/c9.png",
                "primary_color": "#0A4D92"
            }
        }
    
    Example Payload (Org-Owned Team):
        {
            "name": "Team Liquid Academy",
            "game_id": 1,
            "organization_id": 42,
            "region": "NA"
        }
    """
    name = serializers.CharField(
        required=True,
        min_length=3,
        max_length=50,
        help_text="Team display name"
    )
    game_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        help_text="Game ID from games table (deprecated - use game_slug)"
    )
    game_slug = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="Game slug identifier (preferred over game_id)"
    )
    organization_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        help_text="Organization ID (for org-owned teams)"
    )
    region = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=50,
        help_text="Team home country/region (free-form, e.g. 'United States', 'BD')"
    )
    tag = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=5,
        help_text="Team tag/abbreviation (2-5 chars, optional)"
    )
    tagline = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=100,
        help_text="Team motto/tagline (optional)"
    )
    description = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Team description/bio (optional)"
    )
    logo = serializers.ImageField(
        required=False,
        allow_null=True,
        help_text="Team logo file upload (optional)"
    )
    banner = serializers.ImageField(
        required=False,
        allow_null=True,
        help_text="Team banner file upload (optional)"
    )
    primary_color = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=7,
        help_text="Primary team color (hex format, e.g., #3B82F6)"
    )
    accent_color = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=7,
        help_text="Accent team color (hex format, e.g., #10B981)"
    )
    inherit_branding = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Inherit org branding (org-owned teams only)"
    )
    manager_email = serializers.EmailField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Email of user to invite as MANAGER (optional)"
    )
    member_invites = serializers.JSONField(
        required=False,
        allow_null=True,
        help_text="Optional list of players to invite (email or DeltaCrown public_id/username)"
    )
    branding = TeamBrandingSerializer(required=False, allow_null=True)

    def validate_primary_color(self, value: str) -> str:
        return validate_hex_color_value(value)

    def validate_accent_color(self, value: str) -> str:
        return validate_hex_color_value(value)
    
    def validate_name(self, value: str) -> str:
        """Validate team name."""
        value = value.strip()
        
        # Check for prohibited patterns
        if value.lower() in ['admin', 'api', 'system', 'test']:
            raise serializers.ValidationError(
                "This team name is reserved.",
                code="reserved_name"
            )
        
        return value
    
    def validate(self, data):
        """Cross-field validation - convert game_slug to game_id for vNext Team."""
        from apps.games.models import Game
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError as DjangoValidationError
        
        game_slug = data.get('game_slug')
        game_id = data.get('game_id')
        
        # Must provide either game_slug or game_id
        if not game_slug and not game_id:
            raise serializers.ValidationError({
                'game': 'Either game_slug or game_id is required.'
            })
        
        # If game_slug provided, resolve to game_id for vNext Team.game_id (IntegerField)
        if game_slug:
            try:
                game = Game.objects.get(slug=game_slug, is_active=True)
                # vNext Team uses game_id IntegerField, not game CharField
                data['game_id'] = game.id
                data['game_slug'] = game_slug  # Keep slug for reference
            except Game.DoesNotExist:
                raise serializers.ValidationError({
                    'game_slug': 'Invalid game selected.'
                })

        # Normalize and validate optional member invites payload
        raw_invites = data.get('member_invites')
        if raw_invites in (None, '', []):
            data['member_invites'] = []
            return data

        if not isinstance(raw_invites, list):
            raise serializers.ValidationError({
                'member_invites': 'member_invites must be a JSON list.'
            })

        cleaned: list[str] = []
        seen: set[str] = set()
        for item in raw_invites:
            if item is None:
                continue
            value = str(item).strip()
            if not value:
                continue

            # Basic bounds to prevent abuse
            if len(value) > 150:
                raise serializers.ValidationError({
                    'member_invites': 'Invite entries must be 150 characters or less.'
                })

            dedupe_key = value.lower()
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)

            if '@' in value:
                try:
                    validate_email(value)
                except DjangoValidationError:
                    raise serializers.ValidationError({
                        'member_invites': f"Invalid email invite: {value}"
                    })
                cleaned.append(value.lower())
            else:
                # Allow public_id (DC-YY-NNNNNN) or username-like tokens
                if len(value) > 64:
                    raise serializers.ValidationError({
                        'member_invites': 'Non-email invite identifiers must be 64 characters or less.'
                    })
                cleaned.append(value)

        if len(cleaned) > 10:
            raise serializers.ValidationError({
                'member_invites': 'You can invite up to 10 members during team creation.'
            })

        data['member_invites'] = cleaned
        
        return data
