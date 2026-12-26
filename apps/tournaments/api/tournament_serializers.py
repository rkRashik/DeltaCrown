"""
Tournament API - Serializers for Tournament CRUD

DRF serializers for tournament creation, update, and management.

Module: 2.1 - Tournament Creation & Management (Backend Only)
Source Documents:
- Documents/Planning/PART_2.2_SERVICES_INTEGRATION.md (Tournament Service)
- Documents/Planning/PART_3.1_DATABASE_DESIGN_ERD.md (Tournament Models)
- Documents/ExecutionPlan/Core/02_TECHNICAL_STANDARDS.md (API Standards)

Architecture Decisions:
- ADR-001: Service Layer Pattern - Validation in serializers, business logic in services
- ADR-002: API Design Patterns - RESTful, consistent error responses
- ADR-008: Security - IDs-only discipline, no PII exposure
"""

import json
from decimal import Decimal
from typing import Dict, Any
from rest_framework import serializers
from django.contrib.postgres.fields import ArrayField
from apps.tournaments.models.tournament import Tournament
from apps.games.models.game import Game
from apps.tournaments.services.tournament_service import TournamentService
from apps.tournaments.services.format_advisor import validate_format_participants
from apps.tournaments.services.match_settings import fields_for
from apps.tournaments.services.public_presentation import public_description


class GameSerializer(serializers.ModelSerializer):
    """Minimal game serializer for tournament relations."""
    
    class Meta:
        model = Game
        fields = ['id', 'name', 'display_name', 'slug', 'icon', 'is_active']
        read_only_fields = ['id', 'name', 'display_name', 'slug', 'icon', 'is_active']


class TournamentListSerializer(serializers.ModelSerializer):
    """
    Lightweight serializer for tournament list views.
    
    Returns minimal fields for list endpoints with pagination.
    Frontend can fetch full details via detail endpoint.
    
    Module 2.4: Enhanced with ID fields for IDs-only discipline.
    """
    
    game_id = serializers.IntegerField(source='game.id', read_only=True)
    game_name = serializers.CharField(source='game.name', read_only=True)
    organizer_id = serializers.IntegerField(source='organizer.id', read_only=True)
    organizer_username = serializers.CharField(source='organizer.username', read_only=True)
    participant_count = serializers.SerializerMethodField()
    effective_status = serializers.SerializerMethodField()
    
    class Meta:
        model = Tournament
        fields = [
            'id',
            'slug',
            'name',
            'game_id',
            'game_name',
            'organizer_id',
            'organizer_username',
            'status',
            'effective_status',
            'format',
            'participation_type',
            'platform',
            'max_participants',
            'participant_count',
            'registration_start',
            'registration_end',
            'tournament_start',
            'prize_pool',
            'prize_currency',
            'has_entry_fee',
            'entry_fee_amount',
            'thumbnail_image',
            'is_official',
            'created_at',
        ]
    
    def get_participant_count(self, obj):
        """Count registered participants (cached via annotation if available)."""
        if hasattr(obj, 'participant_count'):
            return obj.participant_count
        return obj.registrations.filter(status='confirmed').count()

    def get_effective_status(self, obj):
        """Return effective status considering inner-stage state for GROUP_PLAYOFF."""
        if hasattr(obj, 'get_effective_status'):
            return obj.get_effective_status()
        return obj.status


class TournamentDetailSerializer(serializers.ModelSerializer):
    """
    Comprehensive serializer for tournament detail views.
    
    Returns all fields needed for tournament detail page.
    Includes game details, organizer info, media URLs.
    """
    
    game = GameSerializer(read_only=True)
    organizer_id = serializers.IntegerField(source='organizer.id', read_only=True)
    organizer_username = serializers.CharField(source='organizer.username', read_only=True)
    description = serializers.SerializerMethodField()
    participant_count = serializers.SerializerMethodField()
    can_register = serializers.SerializerMethodField()
    
    class Meta:
        model = Tournament
        fields = [
            # Basic info
            'id',
            'slug',
            'name',
            'description',
            'status',
            'is_official',
            
            # Game
            'game',
            
            # Organizer
            'organizer_id',
            'organizer_username',
            
            # Format
            'format',
            'participation_type',
            'max_participants',
            'min_participants',
            'participant_count',
            
            # Dates
            'registration_start',
            'registration_end',
            'tournament_start',
            'tournament_end',
            'timezone_name',
            'published_at',
            'created_at',
            'updated_at',
            
            # Prize
            'prize_pool',
            'prize_currency',
            'prize_deltacoin',
            'prize_distribution',
            
            # Entry fee
            'has_entry_fee',
            'entry_fee_amount',
            'entry_fee_currency',
            'entry_fee_deltacoin',
            'payment_methods',
            
            # Fee waiver
            'enable_fee_waiver',
            'fee_waiver_top_n_teams',
            
            # Media
            'banner_image',
            'thumbnail_image',
            'rules_pdf',
            'promo_video_url',
            'stream_youtube_url',
            'stream_twitch_url',
            
            # Features
            'enable_check_in',
            'check_in_minutes_before',
            'enable_dynamic_seeding',
            'enable_live_updates',
            'enable_certificates',
            'enable_challenges',
            'enable_fan_voting',
            
            # Rules
            'rules_text',
            
            # SEO
            'meta_description',
            'meta_keywords',
            
            # Helper fields
            'can_register',
        ]
        read_only_fields = ['id', 'slug', 'status', 'created_at', 'updated_at', 'published_at']

    def get_description(self, obj):
        return public_description(obj.description)
    
    def get_participant_count(self, obj):
        """Count registered participants (cached via annotation if available)."""
        if hasattr(obj, 'participant_count'):
            return obj.participant_count
        return obj.registrations.filter(status='confirmed').count()
    
    def get_can_register(self, obj):
        """Check if tournament is accepting registrations."""
        if obj.status not in ['published', 'registration_open']:
            return False
        
        # Check participant limit
        participant_count = self.get_participant_count(obj)
        if participant_count >= obj.max_participants:
            return False
        
        # Check registration window
        from django.utils import timezone
        now = timezone.now()
        if now < obj.registration_start or now > obj.registration_end:
            return False
        
        return True


class TournamentCreateSerializer(serializers.Serializer):
    """
    Serializer for creating tournaments (DRAFT status).
    
    Delegates to TournamentService.create_tournament() for business logic.
    Validates input but does not create model directly.
    """
    
    # Required fields
    name = serializers.CharField(max_length=200)
    game_id = serializers.IntegerField()
    format = serializers.ChoiceField(choices=Tournament.FORMAT_CHOICES)
    max_participants = serializers.IntegerField(min_value=2, max_value=256)
    registration_start = serializers.DateTimeField()
    registration_end = serializers.DateTimeField()
    tournament_start = serializers.DateTimeField()
    
    # Optional fields
    description = serializers.CharField(required=False, allow_blank=True, default='')
    platform = serializers.ChoiceField(choices=Tournament.PLATFORM_CHOICES, required=False)
    timezone_name = serializers.CharField(max_length=64, required=False)
    mode = serializers.ChoiceField(choices=Tournament.MODE_CHOICES, required=False)
    venue_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    venue_address = serializers.CharField(required=False, allow_blank=True)
    venue_city = serializers.CharField(max_length=100, required=False, allow_blank=True)
    venue_map_url = serializers.URLField(required=False, allow_blank=True)
    social_discord = serializers.URLField(required=False, allow_blank=True)
    social_website = serializers.URLField(required=False, allow_blank=True)
    support_info = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    participation_type = serializers.ChoiceField(
        choices=Tournament.PARTICIPATION_TYPE_CHOICES,
        default=Tournament.TEAM
    )
    min_participants = serializers.IntegerField(min_value=2, required=False, default=2)
    tournament_end = serializers.DateTimeField(required=False, allow_null=True)
    # Team events: stored where the TOC lineup and match settings read them.
    roster_min = serializers.IntegerField(min_value=1, max_value=50, required=False)
    roster_max = serializers.IntegerField(min_value=1, max_value=50, required=False)
    roster_subs = serializers.IntegerField(min_value=0, max_value=50, required=False)
    server_region = serializers.CharField(max_length=80, required=False, allow_blank=True)
    
    # Prize fields
    prize_pool = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, default=Decimal('0.00'))
    prize_currency = serializers.CharField(max_length=10, required=False, default='BDT')
    prize_deltacoin = serializers.IntegerField(min_value=0, required=False, default=0)
    prize_distribution = serializers.JSONField(required=False, default=dict)
    
    # Entry fee fields
    has_entry_fee = serializers.BooleanField(default=False)
    entry_fee_amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        default=Decimal('0.00')
    )
    entry_fee_currency = serializers.CharField(max_length=10, required=False, default='BDT')
    entry_fee_deltacoin = serializers.IntegerField(min_value=0, required=False, default=0)
    payment_methods = serializers.ListField(
        child=serializers.ChoiceField(choices=Tournament.PAYMENT_METHOD_CHOICES),
        required=False,
        default=list
    )
    
    # Fee waiver
    enable_fee_waiver = serializers.BooleanField(default=False)
    fee_waiver_top_n_teams = serializers.IntegerField(min_value=0, required=False, default=0)
    
    # Media fields
    banner_image = serializers.ImageField(required=False, allow_null=True)
    thumbnail_image = serializers.ImageField(required=False, allow_null=True)
    rules_pdf = serializers.FileField(required=False, allow_null=True)
    promo_video_url = serializers.URLField(required=False, allow_blank=True, default='')
    stream_youtube_url = serializers.URLField(required=False, allow_blank=True, default='')
    stream_twitch_url = serializers.URLField(required=False, allow_blank=True, default='')
    
    # Feature flags
    enable_check_in = serializers.BooleanField(default=True)
    check_in_minutes_before = serializers.IntegerField(min_value=5, max_value=120, required=False, default=15)
    enable_dynamic_seeding = serializers.BooleanField(default=False)
    enable_live_updates = serializers.BooleanField(default=True)
    enable_certificates = serializers.BooleanField(default=True)
    enable_challenges = serializers.BooleanField(default=False)
    enable_fan_voting = serializers.BooleanField(default=False)
    
    # Rules
    rules_text = serializers.CharField(required=False, allow_blank=True, default='')
    
    # SEO
    meta_description = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')
    meta_keywords = serializers.ListField(
        child=serializers.CharField(max_length=50),
        required=False,
        default=list
    )
    
    # Official status (staff only)
    is_official = serializers.BooleanField(default=False)
    
    # ── Multipart / JSON-string field normalisation ───────────────────────────
    # When the request arrives as multipart/form-data, complex fields
    # (JSONField, ListField) are encoded as JSON strings by the JS client.
    # Parse them before DRF's normal field-level validation runs.
    _MULTIPART_JSON_FIELDS = ("prize_distribution", "payment_methods", "meta_keywords")
    _MULTIPART_JSON_DEFAULTS = {
        "prize_distribution": {},
        "payment_methods": [],
        "meta_keywords": [],
    }

    def _normalise_multipart_json_fields(self, data):
        for field_name in self._MULTIPART_JSON_FIELDS:
            if field_name not in data:
                continue

            value = data[field_name]
            if value == "" or value is None:
                default = self._MULTIPART_JSON_DEFAULTS[field_name]
                data[field_name] = default.copy()
                continue

            if isinstance(value, str):
                try:
                    data[field_name] = json.loads(value)
                except (ValueError, TypeError):
                    raise serializers.ValidationError({
                        field_name: "Invalid JSON payload."
                    })
        return data

    def to_internal_value(self, data):
        if hasattr(data, "getlist"):
            # QueryDict from multipart — mutable copy so we can rewrite values.
            data = data.copy()
            data = self._normalise_multipart_json_fields(data)
        elif isinstance(data, dict):
            data = data.copy()
            data = self._normalise_multipart_json_fields(data)
        return super().to_internal_value(data)

    def validate(self, attrs):
        """
        Cross-field validation.

        Validates:
        - Date order (reg_start < reg_end < tournament_start)
        - Participant counts (min <= max)
        - Game exists and is active
        """
        # Validate dates
        reg_start = attrs['registration_start']
        reg_end = attrs['registration_end']
        tour_start = attrs['tournament_start']
        
        if reg_start >= reg_end:
            raise serializers.ValidationError({
                'registration_end': 'Registration end must be after registration start'
            })
        if reg_end >= tour_start:
            raise serializers.ValidationError({
                'tournament_start': 'Tournament start must be after registration end'
            })
        if attrs.get('tournament_end') and attrs['tournament_end'] <= tour_start:
            raise serializers.ValidationError({'tournament_end': 'Tournament end must be after the start.'})
        user = getattr(self.context.get('request'), 'user', None)
        if attrs.get('is_official') and (not user or not (user.is_staff or user.is_superuser)):
            raise serializers.ValidationError({'is_official': 'Only staff can create official events.'})
        if attrs.get('mode', Tournament.ONLINE) != Tournament.ONLINE:
            if not user or not (user.is_staff or user.is_superuser):
                raise serializers.ValidationError({'mode': 'Only staff can create a LAN or hybrid event.'})
            missing_venue_fields = {
                field: 'Required for LAN and hybrid events.'
                for field in ('venue_name', 'venue_address') if not attrs.get(field)
            }
            if missing_venue_fields:
                raise serializers.ValidationError(missing_venue_fields)
        if 'timezone_name' in attrs:
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

            try:
                ZoneInfo(attrs['timezone_name'])
            except (ZoneInfoNotFoundError, ValueError):
                raise serializers.ValidationError({'timezone_name': 'Select a valid timezone.'})

        distribution = attrs.get('prize_distribution')
        percent_fields = ('first_percent', 'second_percent', 'third_percent')
        if isinstance(distribution, dict) and (
            'percent' in distribution or any(field in distribution for field in percent_fields)
        ):
            shares = distribution.get('percent')
            if 'percent' in distribution and (
                not isinstance(shares, dict) or not set(shares) <= {'1', '2', '3'}
            ):
                raise serializers.ValidationError({'prize_distribution': 'Use first, second and third place shares.'})
            percentages = [
                shares.get(str(rank), 0) if shares is not None else distribution.get(field, 0)
                for rank, field in enumerate(percent_fields, 1)
            ]
            if any(type(percent) is not int or not 0 <= percent <= 100 for percent in percentages):
                raise serializers.ValidationError({'prize_distribution': 'Each share must be a whole percentage from 0 to 100.'})
            if (attrs.get('prize_pool') or attrs.get('prize_deltacoin')) and sum(percentages) != 100:
                raise serializers.ValidationError({'prize_distribution': 'Prize shares must add up to 100%.'})
            if shares is None:
                attrs['prize_distribution'] = {
                    'percent': {str(rank): share for rank, share in enumerate(percentages, 1)},
                }
        
        # Validate participants
        min_parts = attrs.get('min_participants', 2)
        max_parts = attrs['max_participants']
        if min_parts > max_parts:
            raise serializers.ValidationError({
                'min_participants': 'Minimum participants cannot exceed maximum'
            })
        
        # Validate game exists
        try:
            game = Game.objects.get(id=attrs['game_id'], is_active=True)
        except Game.DoesNotExist:
            raise serializers.ValidationError({
                'game_id': f"Game with ID {attrs['game_id']} not found or is inactive"
            })

        sizes = {
            key: attrs.pop(field) for field, key in
            (('roster_min', 'min_roster_size'), ('roster_max', 'max_roster_size'), ('roster_subs', 'max_subs'))
            if field in attrs
        }
        if sizes.get('min_roster_size', 1) > sizes.get('max_roster_size', 50):
            raise serializers.ValidationError({'roster_max': 'The most players cannot be below the fewest.'})
        if sizes and attrs.get('participation_type') == Tournament.TEAM:
            attrs['config'] = {'rosters': sizes}
        server = attrs.pop('server_region', '').strip()
        if server and any(field[0] == 'server_region' for field in fields_for(game.slug)):
            attrs['match_settings'] = {'values': {'server_region': server}}

        # Format-aware participant sanity (hard errors block; warnings are
        # exposed via context for the view layer to surface in responses).
        format_errors, format_warnings = validate_format_participants(
            attrs.get('format'), min_parts, max_parts,
        )
        if format_errors:
            raise serializers.ValidationError({'format': format_errors})
        if format_warnings:
            self._format_warnings = format_warnings

        return attrs

    @property
    def format_warnings(self):
        return getattr(self, '_format_warnings', [])

    def create(self, validated_data):
        """
        Create tournament via TournamentService.
        
        Args:
            validated_data: Validated input data
        
        Returns:
            Tournament instance in DRAFT status
        """
        user = self.context['request'].user
        tournament = TournamentService.create_tournament(
            organizer=user,
            data=validated_data
        )
        return tournament


class TournamentUpdateSerializer(serializers.Serializer):
    """
    Serializer for updating tournaments (DRAFT status only).
    
    All fields are optional for partial updates.
    Delegates to TournamentService.update_tournament().
    """
    
    # Basic fields (optional)
    name = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    format = serializers.ChoiceField(choices=Tournament.FORMAT_CHOICES, required=False)
    participation_type = serializers.ChoiceField(choices=Tournament.PARTICIPATION_TYPE_CHOICES, required=False)
    max_participants = serializers.IntegerField(min_value=2, max_value=256, required=False)
    min_participants = serializers.IntegerField(min_value=2, required=False)
    
    # Dates (optional)
    registration_start = serializers.DateTimeField(required=False)
    registration_end = serializers.DateTimeField(required=False)
    tournament_start = serializers.DateTimeField(required=False)
    tournament_end = serializers.DateTimeField(required=False, allow_null=True)
    
    # Prize fields (optional)
    prize_pool = serializers.DecimalField(max_digits=10, decimal_places=2, required=False)
    prize_currency = serializers.CharField(max_length=10, required=False)
    prize_deltacoin = serializers.IntegerField(min_value=0, required=False)
    prize_distribution = serializers.JSONField(required=False)
    
    # Entry fee fields (optional)
    has_entry_fee = serializers.BooleanField(required=False)
    entry_fee_amount = serializers.DecimalField(max_digits=10, decimal_places=2, required=False)
    entry_fee_currency = serializers.CharField(max_length=10, required=False)
    entry_fee_deltacoin = serializers.IntegerField(min_value=0, required=False)
    payment_methods = serializers.ListField(
        child=serializers.ChoiceField(choices=Tournament.PAYMENT_METHOD_CHOICES),
        required=False
    )
    
    # Fee waiver (optional)
    enable_fee_waiver = serializers.BooleanField(required=False)
    fee_waiver_top_n_teams = serializers.IntegerField(min_value=0, required=False)
    
    # Media fields (optional)
    banner_image = serializers.ImageField(required=False, allow_null=True)
    thumbnail_image = serializers.ImageField(required=False, allow_null=True)
    rules_pdf = serializers.FileField(required=False, allow_null=True)
    promo_video_url = serializers.URLField(required=False, allow_blank=True)
    stream_youtube_url = serializers.URLField(required=False, allow_blank=True)
    stream_twitch_url = serializers.URLField(required=False, allow_blank=True)
    
    # Feature flags (optional)
    enable_check_in = serializers.BooleanField(required=False)
    check_in_minutes_before = serializers.IntegerField(min_value=5, max_value=120, required=False)
    enable_dynamic_seeding = serializers.BooleanField(required=False)
    enable_live_updates = serializers.BooleanField(required=False)
    enable_certificates = serializers.BooleanField(required=False)
    enable_challenges = serializers.BooleanField(required=False)
    enable_fan_voting = serializers.BooleanField(required=False)
    
    # Rules (optional)
    rules_text = serializers.CharField(required=False, allow_blank=True)
    
    # SEO (optional)
    meta_description = serializers.CharField(max_length=300, required=False, allow_blank=True)
    meta_keywords = serializers.ListField(
        child=serializers.CharField(max_length=50),
        required=False
    )
    
    # Game change (optional, but validated)
    game_id = serializers.IntegerField(required=False)
    
    def validate(self, attrs):
        """
        Cross-field validation for updates.

        Only validates fields that are present in the update. For format/
        participant validation, fall back to the existing instance values when
        the partial update doesn't include all three keys.
        """
        # Validate game if provided
        if 'game_id' in attrs:
            try:
                Game.objects.get(id=attrs['game_id'], is_active=True)
            except Game.DoesNotExist:
                raise serializers.ValidationError({
                    'game_id': f"Game with ID {attrs['game_id']} not found or is inactive"
                })

        # min <= max sanity for partial updates that touch either bound.
        instance = getattr(self, 'instance', None)
        eff_min = attrs.get('min_participants', getattr(instance, 'min_participants', None))
        eff_max = attrs.get('max_participants', getattr(instance, 'max_participants', None))
        if eff_min is not None and eff_max is not None and eff_min > eff_max:
            raise serializers.ValidationError({
                'min_participants': 'Minimum participants cannot exceed maximum'
            })

        # Format-aware sanity, only run when the partial actually changes
        # format or participant counts.
        if any(k in attrs for k in ('format', 'min_participants', 'max_participants')):
            eff_format = attrs.get('format', getattr(instance, 'format', None))
            format_errors, format_warnings = validate_format_participants(
                eff_format, eff_min, eff_max,
            )
            if format_errors:
                raise serializers.ValidationError({'format': format_errors})
            if format_warnings:
                self._format_warnings = format_warnings

        return attrs

    @property
    def format_warnings(self):
        return getattr(self, '_format_warnings', [])

    def update(self, instance, validated_data):
        """
        Update tournament via TournamentService.
        
        Args:
            instance: Tournament instance to update
            validated_data: Validated partial update data
        
        Returns:
            Updated Tournament instance
        """
        user = self.context['request'].user
        tournament = TournamentService.update_tournament(
            tournament_id=instance.id,
            user=user,
            data=validated_data
        )
        return tournament


class TournamentPublishSerializer(serializers.Serializer):
    """
    Serializer for publishing tournaments (DRAFT → PUBLISHED/REGISTRATION_OPEN).
    
    No input fields required, just triggers the publish action.
    """
    
    def save(self, **kwargs):
        """
        Publish tournament via TournamentService.
        
        Returns:
            Published Tournament instance
        """
        tournament = self.instance
        user = self.context['request'].user
        published_tournament = TournamentService.publish_tournament(
            tournament_id=tournament.id,
            user=user
        )
        return published_tournament


class TournamentCancelSerializer(serializers.Serializer):
    """
    Serializer for cancelling tournaments.
    
    Accepts optional reason field for audit trail.
    """
    
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')
    
    def save(self, **kwargs):
        """
        Cancel tournament via TournamentService.
        
        Returns:
            Cancelled Tournament instance
        """
        tournament = self.instance
        user = self.context['request'].user
        reason = self.validated_data.get('reason', '')
        
        cancelled_tournament = TournamentService.cancel_tournament(
            tournament_id=tournament.id,
            user=user,
            reason=reason
        )
        return cancelled_tournament
