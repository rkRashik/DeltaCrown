"""
Tournament Service - Business logic for tournament operations.

Source Documents:
- Documents/Planning/PART_2.2_SERVICES_INTEGRATION.md (Section 2: Service Layer Architecture)
- Documents/Planning/PART_2.1_ARCHITECTURE_FOUNDATIONS.md (Section 3.1: Core App)
- Documents/ExecutionPlan/Core/01_ARCHITECTURE_DECISIONS.md (ADR-001: Service Layer Pattern)

Architecture Decisions:
- ADR-001: Service Layer Pattern - All business logic in services, not views or models
- ADR-003: Soft Delete Strategy - Cancel uses soft delete

Responsibilities:
- Tournament creation with validation
- Tournament publishing (draft → published)
- Tournament cancellation with soft delete
- Version management and audit trail

Usage:
    from apps.tournaments.services import TournamentService
    
    # Create tournament
    tournament = TournamentService.create_tournament(
        organizer=request.user,
        data={
            'name': 'DeltaCrown Valorant Cup',
            'game_id': game.id,
            'format': 'single_elimination',
            ...
        }
    )
    
    # Publish tournament
    TournamentService.publish_tournament(
        tournament_id=tournament.id,
        user=request.user
    )
    
    # Cancel tournament
    TournamentService.cancel_tournament(
        tournament_id=tournament.id,
        user=request.user,
        reason='Insufficient registrations'
    )
"""

from typing import Dict, Optional, Any, TYPE_CHECKING
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import transaction, IntegrityError
from django.utils import timezone
from apps.tournaments.models.tournament import Tournament, TournamentVersion
from apps.tournaments.services.rich_text import RICH_TEXT_FIELDS, clean_rich_text_source
from apps.games.models.game import Game
import logging

if TYPE_CHECKING:
    from apps.tournaments.models import Bracket

logger = logging.getLogger(__name__)


class TournamentService:
    """
    Service class for tournament business logic.
    
    All tournament operations should go through this service layer to ensure:
    - Consistent validation
    - Audit trail via version management
    - Transaction safety
    - Business rule enforcement
    """
    
    @staticmethod
    @transaction.atomic
    def create_tournament(organizer, data: Dict[str, Any]) -> Tournament:
        """
        Create a new tournament with validation.
        
        Args:
            organizer: User creating the tournament
            data: Dictionary containing tournament configuration
                Required fields:
                    - name (str): Tournament name
                    - game_id (int): ID of the game
                    - format (str): Tournament format
                    - max_participants (int): Maximum participants
                    - registration_start (datetime): When registration opens
                    - registration_end (datetime): When registration closes
                    - tournament_start (datetime): When tournament begins
                Optional fields:
                    - description (str)
                    - participation_type (str): 'team' or 'solo'
                    - min_participants (int)
                    - prize_pool (Decimal)
                    - entry_fee_amount (Decimal)
                    - payment_methods (list)
                    - (and all other Tournament model fields)
        
        Returns:
            Tournament: Created tournament instance in DRAFT status
        
        Raises:
            ValidationError: If validation fails
            Game.DoesNotExist: If game_id is invalid
        
        Example:
            >>> tournament = TournamentService.create_tournament(
            ...     organizer=request.user,
            ...     data={
            ...         'name': 'DeltaCrown Valorant Cup',
            ...         'game_id': 1,
            ...         'format': 'single_elimination',
            ...         'max_participants': 16,
            ...         'registration_start': datetime(2025, 11, 10),
            ...         'registration_end': datetime(2025, 11, 15),
            ...         'tournament_start': datetime(2025, 11, 16),
            ...     }
            ... )
        """
        # Validate required fields
        required_fields = [
            'name', 'game_id', 'format', 'max_participants',
            'registration_start', 'registration_end', 'tournament_start'
        ]
        missing_fields = [field for field in required_fields if field not in data]
        if missing_fields:
            raise ValidationError(f"Missing required fields: {', '.join(missing_fields)}")
        
        # Get game
        try:
            game = Game.objects.get(id=data['game_id'], is_active=True)
        except Game.DoesNotExist:
            raise ValidationError(f"Game with ID {data['game_id']} not found or is inactive")
        
        # Validate dates
        reg_start = data['registration_start']
        reg_end = data['registration_end']
        tour_start = data['tournament_start']
        
        if reg_start >= reg_end:
            raise ValidationError("Registration start must be before registration end")
        if reg_end >= tour_start:
            raise ValidationError("Registration must end before tournament starts")
        
        # Validate participants
        max_participants = data['max_participants']
        min_participants = data.get('min_participants', 2)
        if min_participants > max_participants:
            raise ValidationError("Minimum participants cannot exceed maximum participants")
        if min_participants < 2:
            raise ValidationError("Minimum participants must be at least 2")
        
        # Create tournament
        tournament = Tournament(
            name=data['name'],
            description=clean_rich_text_source(data.get('description', '')),
            organizer=organizer,
            game=game,
            format=data['format'],
            platform=data.get('platform', Tournament.PC),
            mode=data.get('mode', Tournament.ONLINE),
            venue_name=data.get('venue_name', ''),
            venue_address=data.get('venue_address', ''),
            venue_city=data.get('venue_city', ''),
            venue_map_url=data.get('venue_map_url', ''),
            participation_type=data.get('participation_type', Tournament.TEAM),
            max_participants=max_participants,
            min_participants=min_participants,
            registration_start=reg_start,
            registration_end=reg_end,
            tournament_start=tour_start,
            tournament_end=data.get('tournament_end'),
            timezone_name=data.get('timezone_name', 'Asia/Dhaka'),
            status=Tournament.DRAFT,
            
            # Prize pool
            prize_pool=data.get('prize_pool', Decimal('0.00')),
            prize_currency=data.get('prize_currency', 'BDT'),
            prize_deltacoin=data.get('prize_deltacoin', 0),
            prize_distribution=data.get('prize_distribution', {}),
            
            # Entry fee
            has_entry_fee=data.get('has_entry_fee', False),
            entry_fee_amount=data.get('entry_fee_amount', Decimal('0.00')),
            entry_fee_currency=data.get('entry_fee_currency', 'BDT'),
            entry_fee_deltacoin=data.get('entry_fee_deltacoin', 0),
            payment_methods=data.get('payment_methods', []),
            
            # Fee waiver
            enable_fee_waiver=data.get('enable_fee_waiver', False),
            fee_waiver_top_n_teams=data.get('fee_waiver_top_n_teams', 0),
            
            # Media
            banner_image=data.get('banner_image'),
            thumbnail_image=data.get('thumbnail_image'),
            rules_pdf=data.get('rules_pdf'),
            promo_video_url=data.get('promo_video_url', ''),
            stream_youtube_url=data.get('stream_youtube_url', ''),
            stream_twitch_url=data.get('stream_twitch_url', ''),
            
            # Features
            enable_check_in=data.get('enable_check_in', True),
            check_in_minutes_before=data.get('check_in_minutes_before', 15),
            enable_dynamic_seeding=data.get('enable_dynamic_seeding', False),
            enable_live_updates=data.get('enable_live_updates', True),
            enable_certificates=data.get('enable_certificates', True),
            enable_challenges=data.get('enable_challenges', False),
            enable_fan_voting=data.get('enable_fan_voting', False),
            
            # Rules
            rules_text=clean_rich_text_source(data.get('rules_text', '')),
            config=data.get('config', {}),
            match_settings=data.get('match_settings', {}),
            social_discord=data.get('social_discord', ''),
            social_website=data.get('social_website', ''),
            support_info=clean_rich_text_source(data.get('support_info', '')),
            
            # SEO
            meta_description=data.get('meta_description', ''),
            meta_keywords=data.get('meta_keywords', []),
            
            # Official status
            is_official=data.get('is_official', False),
        )
        
        # Generate unique slug from name with collision retry.
        from django.utils.text import slugify
        base_slug = slugify(tournament.name)
        slug = base_slug
        counter = 1
        while Tournament.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1
        tournament.slug = slug

        # Full model validation
        tournament.full_clean()

        # Save with IntegrityError guard for the rare concurrent-slug race.
        # Retry up to 4 extra suffix steps before surfacing a clean error.
        _saved = False
        for _attempt in range(5):
            try:
                with transaction.atomic():
                    tournament.save()
                _saved = True
                break
            except IntegrityError as _exc:
                if "slug" not in str(_exc).lower():
                    raise
                counter_retry = counter + _attempt
                tournament.slug = f"{base_slug}-{counter_retry}"
                logger.warning(
                    "Slug collision on attempt %d for base '%s'; retrying as '%s'",
                    _attempt, base_slug, tournament.slug,
                )
        if not _saved:
            raise ValidationError(
                "A tournament with a similar URL already exists. "
                "Please try a different name."
            )
        
        # Create initial version
        TournamentService._create_version(
            tournament=tournament,
            changed_by=organizer,
            change_summary="Tournament created"
        )
        
        return tournament
    
    @staticmethod
    @transaction.atomic
    def publish_tournament(tournament_id: int, user) -> Tournament:
        """
        Publish a tournament (DRAFT → PUBLISHED → REGISTRATION_OPEN).
        
        Args:
            tournament_id: ID of tournament to publish
            user: User performing the publish action
        
        Returns:
            Tournament: Published tournament instance
        
        Raises:
            Tournament.DoesNotExist: If tournament not found
            ValidationError: If tournament cannot be published
        
        Example:
            >>> tournament = TournamentService.publish_tournament(
            ...     tournament_id=42,
            ...     user=request.user
            ... )
        """
        tournament = Tournament.objects.get(id=tournament_id)
        
        # Validate current status
        if tournament.status != Tournament.DRAFT:
            raise ValidationError(f"Cannot publish tournament with status '{tournament.status}'")
        
        # Validate tournament configuration
        tournament.full_clean()
        
        # Set status based on registration timing
        now = timezone.now()
        if now >= tournament.registration_start:
            tournament.status = Tournament.REGISTRATION_OPEN
        else:
            tournament.status = Tournament.PUBLISHED
        
        tournament.published_at = now
        tournament.save(update_fields=['status', 'published_at'])
        
        # Create version
        TournamentService._create_version(
            tournament=tournament,
            changed_by=user,
            change_summary=f"Tournament published (status: {tournament.status})"
        )
        
        return tournament
    
    @staticmethod
    @transaction.atomic
    def update_tournament(tournament_id: int, user, data: Dict[str, Any]) -> Tournament:
        """
        Update tournament configuration (DRAFT status only).
        
        Args:
            tournament_id: ID of tournament to update
            user: User performing the update (must be organizer)
            data: Dictionary of fields to update (partial updates allowed)
        
        Returns:
            Tournament: Updated tournament instance
        
        Raises:
            Tournament.DoesNotExist: If tournament not found
            ValidationError: If update validation fails or tournament not in DRAFT
            PermissionError: If user is not the organizer
        
        Example:
            >>> tournament = TournamentService.update_tournament(
            ...     tournament_id=42,
            ...     user=request.user,
            ...     data={'max_participants': 32, 'description': 'Updated description'}
            ... )
        
        Note:
            Only tournaments in DRAFT status can be updated.
            Once published, use specific methods for status transitions.
        """
        tournament = Tournament.objects.get(id=tournament_id)
        
        # Verify permission
        if tournament.organizer != user and not user.is_staff:
            raise PermissionError("Only the organizer or staff can update this tournament")
        
        # Validate status
        if tournament.status != Tournament.DRAFT:
            raise ValidationError(
                f"Cannot update tournament with status '{tournament.status}'. "
                "Only DRAFT tournaments can be edited."
            )
        
        # Track changes for audit
        changes = []
        
        # Update fields if provided
        updatable_fields = [
            'name', 'description', 'format', 'participation_type',
            'max_participants', 'min_participants',
            'registration_start', 'registration_end', 'tournament_start', 'tournament_end',
            'prize_pool', 'prize_currency', 'prize_deltacoin', 'prize_distribution',
            'has_entry_fee', 'entry_fee_amount', 'entry_fee_currency', 
            'entry_fee_deltacoin', 'payment_methods',
            'enable_fee_waiver', 'fee_waiver_top_n_teams',
            'banner_image', 'thumbnail_image', 'rules_pdf',
            'promo_video_url', 'stream_youtube_url', 'stream_twitch_url',
            'enable_check_in', 'check_in_minutes_before',
            'enable_dynamic_seeding', 'enable_live_updates',
            'enable_certificates', 'enable_challenges', 'enable_fan_voting',
            'rules_text', 'meta_description', 'meta_keywords',
        ]
        
        for field in updatable_fields:
            if field in data:
                old_value = getattr(tournament, field)
                new_value = data[field]
                if field in RICH_TEXT_FIELDS:
                    new_value = clean_rich_text_source(new_value)
                if old_value != new_value:
                    setattr(tournament, field, new_value)
                    changes.append(f"{field}: {old_value} → {new_value}")
        
        # Special handling for game change
        if 'game_id' in data:
            try:
                from apps.games.services import game_service
                new_game = Game.objects.get(id=data['game_id'], is_active=True)
                if tournament.game != new_game:
                    # Use GameService display names if available
                    old_slug = game_service.normalize_slug(tournament.game.slug)
                    new_slug = game_service.normalize_slug(new_game.slug)
                    old_spec = game_service.get_game(old_slug)
                    new_spec = game_service.get_game(new_slug)
                    old_name = old_spec.display_name if old_spec else tournament.game.name
                    new_name = new_spec.display_name if new_spec else new_game.name
                    changes.append(f"game: {old_name} → {new_name}")
                    tournament.game = new_game
            except Game.DoesNotExist:
                raise ValidationError(f"Game with ID {data['game_id']} not found or is inactive")
        
        # Re-validate dates if any were changed
        if any(field in data for field in ['registration_start', 'registration_end', 'tournament_start']):
            if tournament.registration_start >= tournament.registration_end:
                raise ValidationError("Registration start must be before registration end")
            if tournament.registration_end >= tournament.tournament_start:
                raise ValidationError("Registration must end before tournament starts")
        
        # Re-validate participants if changed
        if 'min_participants' in data or 'max_participants' in data:
            if tournament.min_participants > tournament.max_participants:
                raise ValidationError("Minimum participants cannot exceed maximum participants")
            if tournament.min_participants < 2:
                raise ValidationError("Minimum participants must be at least 2")
        
        # Full model validation
        tournament.full_clean()
        tournament.save()
        
        # Create version if changes were made
        if changes:
            change_summary = f"Tournament updated: {'; '.join(changes[:5])}"
            if len(changes) > 5:
                change_summary += f" (and {len(changes) - 5} more)"
            TournamentService._create_version(
                tournament=tournament,
                changed_by=user,
                change_summary=change_summary
            )
        
        return tournament
    
    @staticmethod
    @transaction.atomic
    def cancel_tournament(tournament_id: int, user, reason: str = '') -> Tournament:
        """
        Cancel a tournament with soft delete.
        
        Args:
            tournament_id: ID of tournament to cancel
            user: User performing the cancellation
            reason: Reason for cancellation (stored in version)
        
        Returns:
            Tournament: Cancelled tournament instance
        
        Raises:
            Tournament.DoesNotExist: If tournament not found
            ValidationError: If tournament cannot be cancelled
        
        Example:
            >>> tournament = TournamentService.cancel_tournament(
            ...     tournament_id=42,
            ...     user=request.user,
            ...     reason='Insufficient registrations'
            ... )
        """
        tournament = Tournament.objects.get(id=tournament_id)
        
        # Validate can be cancelled
        if tournament.status in [Tournament.COMPLETED, Tournament.ARCHIVED]:
            raise ValidationError(f"Cannot cancel tournament with status '{tournament.status}'")
        
        # Set status to cancelled
        tournament.status = Tournament.CANCELLED
        tournament.save(update_fields=['status'])
        
        # Soft delete
        tournament.soft_delete(user=user)
        
        # Create version
        change_summary = f"Tournament cancelled: {reason}" if reason else "Tournament cancelled"
        TournamentService._create_version(
            tournament=tournament,
            changed_by=user,
            change_summary=change_summary
        )
        
        # TODO: Integration points (future modules)
        # - Notify all registered participants
        # - Process refunds if applicable
        # - Cancel scheduled matches
        
        return tournament
    
    @staticmethod
    def _create_version(tournament: Tournament, changed_by, change_summary: str) -> TournamentVersion:
        """
        Create a version snapshot of tournament configuration.
        
        Args:
            tournament: Tournament to snapshot
            changed_by: User making the change
            change_summary: Description of what changed
        
        Returns:
            TournamentVersion: Created version instance
        
        Note:
            This is an internal method called by public service methods.
            Not meant to be called directly from views.
        """
        # Get latest version number
        latest_version = tournament.versions.order_by('-version_number').first()
        new_version_number = (latest_version.version_number + 1) if latest_version else 1
        
        # Serialize tournament configuration
        version_data = {
            'name': tournament.name,
            'description': tournament.description,
            'game_id': tournament.game_id,
            'format': tournament.format,
            'participation_type': tournament.participation_type,
            'max_participants': tournament.max_participants,
            'min_participants': tournament.min_participants,
            'registration_start': tournament.registration_start.isoformat(),
            'registration_end': tournament.registration_end.isoformat(),
            'tournament_start': tournament.tournament_start.isoformat(),
            'prize_pool': str(tournament.prize_pool),
            'prize_currency': tournament.prize_currency,
            'prize_distribution': tournament.prize_distribution,
            'entry_fee_amount': str(tournament.entry_fee_amount),
            'payment_methods': tournament.payment_methods,
            'status': tournament.status,
        }
        
        # Create version record
        version = TournamentVersion.objects.create(
            tournament=tournament,
            version_number=new_version_number,
            version_data=version_data,
            change_summary=change_summary,
            changed_by=changed_by
        )
        
        return version
    
    @staticmethod
    @transaction.atomic
    def rollback_to_version(tournament_id: int, version_number: int, user) -> Tournament:
        """
        Rollback tournament configuration to a previous version.
        
        Args:
            tournament_id: ID of tournament to rollback
            version_number: Version number to rollback to
            user: User performing the rollback
        
        Returns:
            Tournament: Tournament with configuration restored
        
        Raises:
            Tournament.DoesNotExist: If tournament not found
            TournamentVersion.DoesNotExist: If version not found
            ValidationError: If rollback is not allowed
        
        Example:
            >>> tournament = TournamentService.rollback_to_version(
            ...     tournament_id=42,
            ...     version_number=5,
            ...     user=request.user
            ... )
        """
        tournament = Tournament.objects.get(id=tournament_id)
        version = TournamentVersion.objects.get(
            tournament=tournament,
            version_number=version_number
        )
        
        # Validate can rollback
        if tournament.status in [Tournament.LIVE, Tournament.COMPLETED]:
            raise ValidationError("Cannot rollback tournament that is live or completed")
        
        # Restore configuration from version_data
        version_data = version.version_data
        tournament.name = version_data.get('name', tournament.name)
        tournament.description = version_data.get('description', tournament.description)
        tournament.format = version_data.get('format', tournament.format)
        tournament.max_participants = version_data.get('max_participants', tournament.max_participants)
        tournament.prize_pool = Decimal(version_data.get('prize_pool', '0.00'))
        tournament.entry_fee_amount = Decimal(version_data.get('entry_fee_amount', '0.00'))
        # ... restore other fields as needed
        
        tournament.save()
        
        # Mark rollback in version history
        version.rolled_back_at = timezone.now()
        version.rolled_back_by = user
        version.save(update_fields=['rolled_back_at', 'rolled_back_by'])
        
        # Create new version after rollback
        TournamentService._create_version(
            tournament=tournament,
            changed_by=user,
            change_summary=f"Rolled back to version {version_number}"
        )
        
        return tournament
    
    @staticmethod
    @transaction.atomic
    def transition_to_knockout_stage(tournament_id: int) -> "Bracket":
        """
        Transition a GROUP_PLAYOFF tournament from group_stage to knockout_stage.
        
        Steps:
            1. Validate format is GROUP_PLAYOFF
            2. Ensure all group-stage matches are completed
            3. Recalculate final group standings for all groups
            4. Generate knockout bracket from group results
            5. Update tournament stage tracking in config field
            6. (Optional) Trigger notifications to advancers
        
        Args:
            tournament_id: Tournament ID to transition
        
        Returns:
            Bracket: Generated knockout bracket
        
        Raises:
            ValidationError: If tournament not found, wrong format, or group stage incomplete
        
        Example:
            >>> # After all group stage matches complete
            >>> bracket = TournamentService.transition_to_knockout_stage(tournament_id=123)
            >>> print(f"Knockout bracket created with {bracket.participant_count} participants")
        """
        from apps.tournaments.models import Match, Group, GroupStage
        from apps.tournaments.services.group_stage_service import GroupStageService
        from apps.tournaments.services.bracket_service import BracketService
        
        # Load tournament with row lock to prevent concurrent transitions
        # (e.g. signal + reconcile task racing).
        try:
            tournament = Tournament.objects.select_for_update().select_related('game').get(id=tournament_id)
        except Tournament.DoesNotExist:
            raise ValidationError(f"Tournament with ID {tournament_id} not found")
        
        # Validate format
        if tournament.format != Tournament.GROUP_PLAYOFF:
            raise ValidationError(
                f"Can only transition GROUP_PLAYOFF tournaments to knockout stage. "
                f"Tournament '{tournament.name}' has format: {tournament.format}"
            )
        
        # Validate current stage — allow re-entry when bracket exists
        # but no Match objects were created (stuck/repair scenario).
        current_stage = tournament.get_current_stage()
        if current_stage == Tournament.STAGE_KNOCKOUT:
            from apps.brackets.models import Bracket as _Bracket
            existing_bracket = _Bracket.objects.filter(tournament=tournament).first()
            if existing_bracket:
                knockout_match_count = Match.objects.filter(
                    tournament=tournament,
                    bracket=existing_bracket,
                    is_deleted=False,
                ).count()
                if knockout_match_count > 0:
                    raise ValidationError(
                        f"Tournament '{tournament.name}' is already in knockout stage "
                        f"with {knockout_match_count} match(es). "
                        f"Reset bracket first if re-generation is needed."
                    )
                # Bracket exists but zero matches — repair by creating matches
                # from existing nodes instead of regenerating everything.
                logger.info(
                    f"Repairing stuck knockout state for '{tournament.name}': "
                    f"bracket {existing_bracket.id} exists but has 0 matches."
                )
                created_matches = BracketService.create_matches_from_bracket(existing_bracket)
                logger.info(
                    f"Repair complete: created {len(created_matches)} knockout match(es) "
                    f"for tournament '{tournament.name}' from bracket {existing_bracket.id}"
                )
                if not created_matches:
                    logger.warning(
                        f"Repair for '{tournament.name}' created 0 matches. "
                        f"Bracket nodes may lack participant assignments. "
                        f"Consider resetting the bracket and re-generating."
                    )
                return existing_bracket
            # No bracket at all — stage was set prematurely. Reset to group
            # and allow the full generation flow to proceed.
            logger.warning(
                f"Tournament '{tournament.name}' marked as knockout stage but has no bracket. "
                f"Resetting to group stage for fresh generation."
            )
            tournament.set_current_stage(Tournament.STAGE_GROUP, save=True)
        
        # Ensure group-stage matches have been generated and all are finished.
        # Group-stage matches have bracket=NULL.
        from django.db.models import Q
        from apps.tournaments.services.play_in_stage_service import (
            get_play_in_config,
            get_play_in_group,
            is_play_in_enabled,
        )
        play_in_active = is_play_in_enabled(tournament)
        if play_in_active:
            play_in_group = get_play_in_group(tournament)
            play_in_name = get_play_in_config(tournament).get("name", "Second Chance Group")
            if not play_in_group:
                raise ValidationError(
                    f"Cannot transition to knockout stage before {play_in_name} is generated and completed."
                )
            play_in_matches = Match.objects.filter(
                tournament=tournament,
                bracket__isnull=True,
                is_deleted=False,
            ).filter(
                Q(lobby_info__group_id=play_in_group.id)
                | Q(lobby_info__group_id=str(play_in_group.id))
            )
            if not play_in_matches.exists():
                raise ValidationError(
                    f"Cannot transition to knockout stage before {play_in_name} matches are generated."
                )

        group_stage_matches = Match.objects.filter(
            tournament=tournament,
            bracket__isnull=True,  # Group stage matches
            is_deleted=False
        )

        if not group_stage_matches.exists():
            raise ValidationError(
                "Cannot transition to knockout stage before group-stage matches are generated."
            )

        terminal_states = {
            Match.COMPLETED,
            Match.FORFEIT,
            Match.CANCELLED,
        }
        legacy_no_show = getattr(Match, "NO_SHOW", None)
        if legacy_no_show:
            terminal_states.add(legacy_no_show)

        incomplete_matches = group_stage_matches.exclude(state__in=list(terminal_states))
        
        if incomplete_matches.exists():
            count = incomplete_matches.count()
            states = incomplete_matches.values_list('state', flat=True).distinct()
            raise ValidationError(
                f"Cannot transition to knockout stage while {count} group stage match(es) "
                f"are incomplete. Current states: {', '.join(states)}"
            )
        
        from apps.tournaments.models import DisputeRecord
        open_disputes = DisputeRecord.objects.filter(
            submission__match__in=group_stage_matches,
            status__in=[DisputeRecord.OPEN, DisputeRecord.UNDER_REVIEW, DisputeRecord.ESCALATED],
        ).count()
        if open_disputes:
            raise ValidationError(
                f"Cannot draw the playoffs while {open_disputes} group-stage dispute(s) are open."
            )

        # Get all groups and recalculate standings
        groups = Group.objects.filter(
            tournament=tournament,
            is_deleted=False
        )
        
        if not groups.exists():
            raise ValidationError(
                f"Tournament '{tournament.name}' has no groups configured. "
                f"Cannot generate knockout bracket from empty group stage."
            )
        
        logger.info(
            f"Recalculating standings for {groups.count()} groups in tournament '{tournament.name}'"
        )
        
        group_stage = GroupStage.objects.filter(tournament=tournament).first()
        if group_stage:
            try:
                GroupStageService.calculate_group_standings(group_stage.id)
            except Exception as e:
                raise ValidationError(f"Failed to calculate group standings: {str(e)}")
        else:
            # Legacy fallback for datasets without GroupStage rows.
            for group in groups:
                try:
                    GroupStageService.calculate_standings(
                        group_id=group.id,
                        game_slug=tournament.game.slug
                    )
                except Exception as e:
                    raise ValidationError(
                        f"Failed to calculate standings for {group.name}: {str(e)}"
                    )
        
        tied_groups = sorted(
            group.name for group in Group.objects.filter(tournament=tournament, is_deleted=False)
            if (group.config or {}).get('unresolved_ties')
        )
        if tied_groups:
            raise ValidationError(
                f"Cannot draw the playoffs: {', '.join(tied_groups)} has a tie that decides "
                f"qualification or seeding. Resolve it under Brackets → Group standings."
            )

        # Generate knockout bracket from group results
        logger.info(f"Generating knockout bracket for tournament '{tournament.name}'")
        
        try:
            # Read knockout configuration from config (if provided)
            config = tournament.config or {}
            knockout_config = config.get("knockout_config", {})
            bracket_format = knockout_config.get("format", "single-elimination")
            seeding_method = knockout_config.get("seeding_method", "group_standings")
            
            bracket = BracketService.generate_knockout_from_groups(
                tournament_id=tournament_id,
                bracket_format=bracket_format,
                seeding_method=seeding_method
            )
        except ValidationError as e:
            raise ValidationError(f"Failed to generate knockout bracket: {str(e)}")
        
        # Create Match records from BracketNodes that have both participants assigned.
        # Without this step the knockout round exists only as nodes — no
        # schedulable Match objects are created and the TOC matches/schedule
        # tabs stay empty.
        try:
            created_matches = BracketService.create_matches_from_bracket(bracket)
            logger.info(
                f"Created {len(created_matches)} knockout match(es) for "
                f"tournament '{tournament.name}' from bracket {bracket.id}"
            )
        except Exception as e:
            logger.error(f"Failed to create matches from knockout bracket: {e}")
            raise ValidationError(
                f"Knockout bracket was generated but match creation failed: {str(e)}"
            )
        
        # Update tournament stage tracking
        tournament.set_current_stage(Tournament.STAGE_KNOCKOUT, save=True)
        
        # Add stage history entries
        if play_in_active:
            tournament.add_stage_history_entry(
                name=Tournament.STAGE_PLAY_IN,
                status="completed",
                completed_at=timezone.now().isoformat()
            )
        else:
            tournament.add_stage_history_entry(
                name="group_stage",
                status="completed",
                completed_at=timezone.now().isoformat()
            )
        
        tournament.add_stage_history_entry(
            name="knockout_stage",
            status="live",
            started_at=timezone.now().isoformat(),
            bracket_id=bracket.id
        )

        # Ensure current_stage remains stamped after history updates.
        config = tournament.config or {}
        config["current_stage"] = Tournament.STAGE_KNOCKOUT
        config.pop("playoffs_held", None)
        tournament.config = config
        tournament.save(update_fields=["config"])
        
        logger.info(
            f"Tournament '{tournament.name}' transitioned to knockout stage. "
            f"Bracket ID: {bracket.id}, Participants: {bracket.total_participants}"
        )
        
        # Notify participants who advanced to the knockout stage (Module 2.x)
        try:
            from apps.notifications.services import notify as _notify_users
            from apps.tournaments.models import Registration
            from django.contrib.auth import get_user_model
            _User = get_user_model()
            _advancer_user_ids = list(
                Registration.objects.filter(
                    tournament_id=tournament_id,
                    status=Registration.CONFIRMED,
                    is_deleted=False,
                ).values_list('user_id', flat=True).distinct()
            )
            if _advancer_user_ids:
                _recipients = list(_User.objects.filter(id__in=_advancer_user_ids, is_active=True))
                if _recipients:
                    _notify_users(
                        _recipients,
                        event='knockout_stage_advanced',
                        title=f"{tournament.name} — you've advanced to the knockout stage!",
                        body="The group stage is complete. Your knockout bracket match has been generated.",
                        tournament_id=tournament_id,
                    )
        except Exception as _exc:
            logger.warning(f"Advancer notification failed for tournament {tournament_id}: {_exc}")
        
        return bracket
