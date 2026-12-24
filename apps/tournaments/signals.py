"""
Milestone F: Tournament Notification Signals

Django signals for tournament-related events that trigger notifications.

Events Covered:
1. Payment Verified - When staff verifies a payment
2. Payment Rejected - When staff rejects a payment  
3. Payment Refunded - When payment is refunded
4. Match Started - When match transitions to LIVE
5. Match Completed - When match finishes
6. Match Disputed - When match has a dispute
7. Tournament Completed - When tournament finishes

Signal Handlers:
- handle_payment_status_change() - Detects payment status transitions
- handle_match_state_change() - Detects match state transitions  
- handle_tournament_completed() - Detects tournament completion

Feature Flags (settings.py):
- NOTIFICATIONS_EMAIL_ENABLED (default: False)
- NOTIFICATIONS_WEBHOOK_ENABLED (default: False)

Planning Documents:
- Documents/ExecutionPlan/MILESTONES_E_F_PLAN.md
- Documents/ExecutionPlan/MILESTONES_E_F_STATUS.md
"""

import logging
from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.conf import settings

from apps.common.signals import make_status_tracker
from apps.tournaments.models import PaymentVerification, Match, Tournament, FormResponse
from apps.notifications.services import notify

logger = logging.getLogger(__name__)


# Feature flags (with safe defaults)
EMAIL_ENABLED = getattr(settings, 'NOTIFICATIONS_EMAIL_ENABLED', False)
WEBHOOK_ENABLED = getattr(settings, 'NOTIFICATIONS_WEBHOOK_ENABLED', False)


# ===========================
# Payment Notification Signals
# ===========================


def _winner_display_name(match):
    """The winner's public name for notifications, never the raw participant id."""
    if not match.winner_id:
        return 'to be confirmed'
    try:
        from apps.tournaments.services.participant_identity import ParticipantIdentityService
        ident = ParticipantIdentityService.for_match_participants(match.tournament, [match.winner_id]).get(match.winner_id) or {}
        name = ident.get('name')
    except Exception:
        logger.exception('winner name lookup failed for match %s', match.pk)
        name = None
    if name:
        return name
    side = 1 if match.winner_id == match.participant1_id else 2 if match.winner_id == match.participant2_id else 0
    return (getattr(match, f'participant{side}_name', '') if side else '') or 'the winner'

@receiver(post_save, sender=PaymentVerification)
def handle_payment_status_change(sender, instance, created, **kwargs):
    """
    Notify registrant when payment status changes.
    
    Events:
    - payment_verified: Status changes to VERIFIED
    - payment_rejected: Status changes to REJECTED
    - payment_refunded: Status changes to REFUNDED
    
    Recipients: Registration owner (user)
    
    Feature Flags:
    - NOTIFICATIONS_EMAIL_ENABLED: Send email notifications
    - NOTIFICATIONS_WEBHOOK_ENABLED: Send webhook notifications
    """
    # Skip notifications if created (initial submission)
    if created:
        return
    
    # Skip if no status change
    if not hasattr(instance, '_original_status'):
        return
    
    old_status = instance._original_status
    new_status = instance.status
    
    # Skip if status didn't actually change
    if old_status == new_status:
        return
    
    registration = instance.registration
    user = registration.user
    tournament = registration.tournament
    
    # Determine event type and notification content
    event = None
    title = None
    body = None
    email_template = None
    
    if new_status == PaymentVerification.Status.VERIFIED:
        event = 'payment_verified'
        title = f'Payment Verified - {tournament.name}'
        body = f'Your payment for {tournament.name} has been verified. Your registration is now confirmed!'
        email_template = 'payment_verified'
        
        logger.info(
            f"Payment verified: payment_id={instance.id}, registration_id={registration.id}, "
            f"user_id={user.id if user else None}, tournament_id={tournament.id}"
        )
    
    elif new_status == PaymentVerification.Status.REJECTED:
        event = 'payment_rejected'
        rejection_reason = instance.notes.get('rejection_reason', 'Invalid payment details')
        title = f'Payment Rejected - {tournament.name}'
        body = f'Your payment for {tournament.name} has been rejected. Reason: {rejection_reason}. Please resubmit with correct details.'
        email_template = 'payment_rejected'
        
        logger.info(
            f"Payment rejected: payment_id={instance.id}, registration_id={registration.id}, "
            f"user_id={user.id if user else None}, reason='{rejection_reason}'"
        )
    
    elif new_status == PaymentVerification.Status.REFUNDED:
        event = 'payment_refunded'
        refund_reason = instance.notes.get('refund_reason', 'Tournament cancelled or registration cancelled')
        title = f'Payment Refunded - {tournament.name}'
        body = f'Your payment for {tournament.name} has been refunded. Reason: {refund_reason}'
        email_template = 'payment_refunded'
        
        logger.info(
            f"Payment refunded: payment_id={instance.id}, registration_id={registration.id}, "
            f"user_id={user.id if user else None}, reason='{refund_reason}'"
        )
    
    # Send notification if event was triggered
    if event and user:
        notify_kwargs = {
            'recipients': [user],
            'event': event,
            'title': title,
            'body': body,
            'tournament_id': tournament.id,
            'url': f'/tournaments/{tournament.slug}/',
        }
        
        # Add email parameters if enabled
        if EMAIL_ENABLED and email_template:
            notify_kwargs['email_subject'] = title
            notify_kwargs['email_template'] = email_template
            notify_kwargs['email_ctx'] = {
                'user': user,
                'tournament': tournament,
                'registration': registration,
                'payment': instance,
            }
        
        result = notify(**notify_kwargs)
        
        logger.debug(
            f"Payment notification sent: event={event}, created={result.get('created', 0)}, "
            f"email_sent={result.get('email_sent', 0)}"
        )


# Phase 6: DRYed via make_status_tracker (apps/common/signals.py)
track_payment_status_change = make_status_tracker('status', '_original_status')
pre_save.connect(track_payment_status_change, sender=PaymentVerification)


# ===========================
# Match Notification Signals
# ===========================

@receiver(post_save, sender=Match)
def handle_match_state_change(sender, instance, created, **kwargs):
    """
    Notify participants when match state changes.
    
    Events:
    - match_started: State changes to LIVE
    - match_completed: State changes to COMPLETED
    - match_disputed: State changes to DISPUTED
    
    Recipients: Both match participants
    
    Feature Flags:
    - NOTIFICATIONS_EMAIL_ENABLED: Send email notifications
    - NOTIFICATIONS_WEBHOOK_ENABLED: Send webhook notifications
    """
    # Skip notifications if created (initial creation)
    if created:
        return
    
    # Skip if no state change
    if not hasattr(instance, '_original_state'):
        return
    
    old_state = instance._original_state
    new_state = instance.state
    
    # Skip if state didn't actually change
    if old_state == new_state:
        return
    
    tournament = instance.tournament
    
    # Get participants (may be users or teams)
    # For now, we'll need to resolve participants based on participant IDs
    # This is a simplified version - full implementation would need to resolve teams
    recipients = []
    
    # Determine event type and notification content
    event = None
    title = None
    body = None
    email_template = None
    
    if new_state == Match.LIVE:
        event = 'match_started'
        title = f'Match Started - {tournament.name}'
        body = f'Your match in {tournament.name} has started! Join the lobby now.'
        email_template = 'match_started'
        
        logger.info(
            f"Match started: match_id={instance.id}, tournament_id={tournament.id}, "
            f"round={instance.round_number}, match_num={instance.match_number}"
        )
    
    elif new_state == Match.COMPLETED:
        event = 'match_completed'
        winner_identifier = _winner_display_name(instance)
        title = f'Match Completed - {tournament.name}'
        body = f'Your match in {tournament.name} has been completed. Winner: {winner_identifier}'
        email_template = 'match_completed'
        
        logger.info(
            f"Match completed: match_id={instance.id}, tournament_id={tournament.id}, "
            f"winner_id={instance.winner_id}, score={instance.participant1_score}-{instance.participant2_score}"
        )
    
    elif new_state == Match.DISPUTED:
        event = 'match_disputed'
        title = f'Match Disputed - {tournament.name}'
        body = f'A dispute has been raised for your match in {tournament.name}. An organizer will review it soon.'
        email_template = 'match_disputed'
        
        # Disputes hang off the result submission, not the match itself.
        from apps.tournaments.models.dispute import DisputeRecord as _DisputeRecord
        logger.info(
            f"Match disputed: match_id={instance.id}, tournament_id={tournament.id}, "
            f"disputes_count={_DisputeRecord.objects.filter(submission__match=instance).count()}"
        )
    
    # Send notification if event was triggered
    if event:
        logger.debug(
            f"Match state change detected: event={event}, match_id={instance.id}, "
            f"old_state={old_state}, new_state={new_state}"
        )

        # Resolve actual user recipients from participant IDs.
        # For solo tournaments participant IDs are user IDs directly.
        # For team tournaments we look up the registered user for each team.
        try:
            from django.contrib.auth import get_user_model
            from apps.tournaments.models import Registration as _Reg

            User = get_user_model()
            p_ids = [
                pid for pid in [instance.participant1_id, instance.participant2_id]
                if pid is not None
            ]

            if tournament.participation_type == Tournament.SOLO:
                # Participant IDs == user IDs
                recipients = list(User.objects.filter(id__in=p_ids, is_active=True))
            else:
                # Team tournament: resolve via confirmed/active registrations
                user_ids = list(
                    _Reg.objects.filter(
                        tournament=tournament,
                        team_id__in=p_ids,
                        is_deleted=False,
                    ).values_list('user_id', flat=True)
                )
                recipients = list(User.objects.filter(id__in=user_ids, is_active=True))
        except Exception as _exc:
            logger.warning(f"Could not resolve match recipients: {_exc}")
            recipients = []

        if recipients:
            try:
                notify(
                    recipients=recipients,
                    event=event,
                    title=title,
                    body=body,
                    tournament_id=tournament.id,
                    match_id=instance.id,
                )
            except Exception as _exc:
                logger.warning(f"Failed to send match notification ({event}): {_exc}")
        
        # ── Discord match-result webhook on COMPLETED ──
        if new_state == Match.COMPLETED:
            try:
                import os
                from django.conf import settings

                if os.getenv('PYTEST_CURRENT_TEST') or getattr(settings, 'CELERY_LOCAL_FALLBACK_SYNC', False):
                    logger.debug(f"Skipping Discord queue dispatch for match {instance.pk} in local/test mode")
                else:
                    from apps.organizations.tasks.discord_sync import send_match_result_to_discord
                    send_match_result_to_discord.apply_async(args=(instance.pk,), retry=False)
                    logger.info(f"Queued Discord match result for match {instance.pk}")
            except Exception as e:
                logger.error(f"Failed to queue Discord match result: {e}")


@receiver(post_save, sender=Match)
def sync_match_completion_progression(sender, instance, created, **kwargs):
    """
    Post-match completion hook for standings + bracket progression.

    Triggered when a match transitions into a terminal resolved state
    (completed/forfeit). This keeps group standings and bracket advancement
    synchronized even when completion originates from different endpoints.
    """
    if created:
        return

    if not hasattr(instance, '_original_state'):
        return

    old_state = instance._original_state
    new_state = instance.state
    if old_state == new_state:
        return

    if new_state not in (Match.COMPLETED, Match.FORFEIT):
        return

    lobby_info = instance.lobby_info or {}
    raw_group_id = lobby_info.get('group_id')
    try:
        match_group_id = int(raw_group_id) if raw_group_id is not None else None
    except (TypeError, ValueError):
        match_group_id = None

    # 1) Advance bracket nodes for knockout-linked matches.
    if instance.winner_id:
        try:
            from apps.tournaments.services.bracket_service import BracketService

            BracketService.update_bracket_after_match(instance)
        except Exception as exc:
            logger.warning(
                "Bracket progression sync failed after match completion. match_id=%s state=%s err=%s",
                instance.id,
                new_state,
                exc,
            )

    # 2) Recalculate group standings (non-critical — warn only on failure).
    try:
        from apps.tournaments.models.group import Group, GroupStage
        from apps.tournaments.services.group_stage_service import GroupStageService

        tournament = instance.tournament
        groups = Group.objects.filter(
            tournament=tournament,
            is_deleted=False,
        )
        if not groups.exists():
            return

        stage = GroupStage.objects.filter(tournament=tournament).order_by('-created_at').first()
        if match_group_id is not None:
            # Only recompute the specific group containing this match.
            if stage:
                GroupStageService.calculate_group_standings(
                    stage.id,
                    group_ids=[match_group_id],
                    include_scored_data=False,
                )
            else:
                game_slug = getattr(getattr(tournament, 'game', None), 'slug', '') or ''
                GroupStageService.calculate_standings(group_id=match_group_id, game_slug=game_slug)
        # When match_group_id is None the match is not part of the group
        # stage (e.g. knockout round); skip the expensive full-stage recalc.
    except Exception as exc:
        logger.warning(
            "Group standings recalculation failed (non-critical). match_id=%s err=%s",
            instance.id,
            exc,
        )

    # 3) Auto-transition to knockout when all group matches are complete (CRITICAL).
    try:
        from apps.tournaments.models import Bracket as TournamentBracket
        from apps.tournaments.services.tournament_service import TournamentService

        tournament = instance.tournament
        if tournament.format != Tournament.GROUP_PLAYOFF:
            return  # lobbies and league fixtures also have no bracket; only group+playoff has a knockout stage

        # Use bracket__isnull=True to identify group-stage matches (aligned
        # with tournament_service.py).  This is more reliable than checking
        # lobby_info__group_id because bracket is an indexed FK field.
        group_stage_matches = Match.objects.filter(
            tournament=tournament,
            bracket__isnull=True,
            is_deleted=False,
        )

        if not group_stage_matches.exists():
            return

        all_group_matches_finished = not group_stage_matches.exclude(
            state__in=[Match.COMPLETED, Match.FORFEIT, Match.CANCELLED],
        ).exists()

        if not all_group_matches_finished:
            return

        # Check if knockout bracket already exists **with** playable matches.
        # A bracket record with 0 matches means a previous attempt partially
        # failed — allow re-trigger so the transition can repair itself.
        knockout_bracket = TournamentBracket.objects.filter(tournament=tournament).first()
        if knockout_bracket:
            has_knockout_matches = Match.objects.filter(
                tournament=tournament,
                bracket=knockout_bracket,
                is_deleted=False,
            ).exists()
            if has_knockout_matches:
                return
            logger.warning(
                "Tournament %s has bracket %s but no knockout matches — allowing re-generation.",
                tournament.id,
                knockout_bracket.id,
            )

        if (tournament.config or {}).get('playoffs_held') is True:
            return  # reset to correct a result: the organizer draws the playoffs again

        from apps.tournaments.services.play_in_stage_service import is_play_in_enabled
        if is_play_in_enabled(tournament):
            return  # multi-stage play-in tournaments advance via explicit organizer preview & publish

        logger.info(
            "All group matches complete — triggering knockout generation. tournament_id=%s",
            tournament.id,
        )
        TournamentService.transition_to_knockout_stage(tournament.id)
        logger.info(
            "Auto-transitioned tournament to knockout stage. tournament_id=%s",
            tournament.id,
        )
    except Exception as exc:
        logger.error(
            "Knockout generation FAILED for tournament after match completion. "
            "match_id=%s tournament_id=%s err=%s",
            instance.id,
            getattr(instance, 'tournament_id', '?'),
            exc,
            exc_info=True,
        )


# Phase 6: DRYed via make_status_tracker (apps/common/signals.py)
track_match_state_change = make_status_tracker('state', '_original_state')
pre_save.connect(track_match_state_change, sender=Match)


# ===========================
# Tournament Notification Signals
# ===========================

@receiver(post_save, sender=Tournament)
def handle_tournament_status_change(sender, instance, created, **kwargs):
    """
    Handle tournament status transitions.
    
    Events:
    - tournament_published: Status changes to PUBLISHED → Discord announcement
    - tournament_completed: Status changes to COMPLETED → participant notifications
    
    Recipients: All confirmed registrations (for completed)
    
    Feature Flags:
    - NOTIFICATIONS_EMAIL_ENABLED: Send email notifications
    - NOTIFICATIONS_WEBHOOK_ENABLED: Send webhook notifications
    """
    # Skip notifications if created (initial creation)
    if created:
        return
    
    # Skip if no status change
    if not hasattr(instance, '_original_status'):
        return
    
    old_status = instance._original_status
    new_status = instance.status
    
    # Skip if status didn't actually change
    if old_status == new_status:
        return
    
    # ── Discord announcement on PUBLISHED ──
    if new_status == Tournament.PUBLISHED:
        logger.info(
            f"Tournament published: tournament_id={instance.id}, name='{instance.name}'"
        )
        try:
            from apps.organizations.tasks.discord_sync import send_tournament_announcement_to_discord
            send_tournament_announcement_to_discord.delay(instance.pk)
            logger.info(f"Queued Discord announcement for tournament {instance.pk}")
        except Exception as e:
            logger.error(f"Failed to queue Discord tournament announcement: {e}")
        return
    
    # Only notify on COMPLETED transition below
    if new_status != Tournament.COMPLETED:
        return
    
    logger.info(
        f"Tournament completed: tournament_id={instance.id}, name='{instance.name}', "
        f"participants={instance.registrations.filter(status='confirmed').count()}"
    )

    # Retention-policy change (RP — Evidence Lifecycle):
    # Evidence is NO LONGER deleted immediately on tournament completion.
    # Participant screenshots must remain visible in TOC Evidence until:
    #   1. The tournament is COMPLETED (status transition handled here), AND
    #   2. The EVIDENCE_RETENTION_DAYS retention window has elapsed, AND
    #   3. The per-submission isn't disputed/pending/has-open-dispute.
    # A daily beat task (``sweep_eligible_tournaments``) handles the actual
    # purge once these conditions are all satisfied. The signal now just
    # logs the completion event — no cleanup queued here.
    logger.info(
        "Tournament marked completed — evidence retained per policy (retention=%sd, "
        "lifecycle-aware sweep will run via beat task). tournament_id=%s",
        getattr(__import__("django.conf", fromlist=["settings"]).settings,
                "EVIDENCE_RETENTION_DAYS", 30),
        instance.id,
    )
    
    # Get all confirmed participants
    confirmed_registrations = instance.registrations.filter(
        status='confirmed',
        is_deleted=False
    ).select_related('user')
    
    recipients = [reg.user for reg in confirmed_registrations if reg.user]
    
    if not recipients:
        logger.debug(f"No recipients for tournament_completed event: tournament_id={instance.id}")
        return
    
    # Notification content
    event = 'tournament_completed'
    title = f'Tournament Completed - {instance.name}'
    body = f'{instance.name} has been completed! Check the final results and standings.'
    email_template = 'tournament_completed'
    
    notify_kwargs = {
        'recipients': recipients,
        'event': event,
        'title': title,
        'body': body,
        'tournament_id': instance.id,
        'url': f'/tournaments/{instance.slug}/results/',
    }
    
    # Add email parameters if enabled
    if EMAIL_ENABLED:
        notify_kwargs['email_subject'] = title
        notify_kwargs['email_template'] = email_template
        notify_kwargs['email_ctx'] = {
            'tournament': instance,
        }
    
    result = notify(**notify_kwargs)
    
    logger.info(
        f"Tournament completion notifications sent: tournament_id={instance.id}, "
        f"created={result.get('created', 0)}, email_sent={result.get('email_sent', 0)}"
    )


# Phase 6: DRYed via make_status_tracker (apps/common/signals.py)
track_tournament_status_change = make_status_tracker('status', '_original_status')
pre_save.connect(track_tournament_status_change, sender=Tournament)


# ===========================
# User Profile Match History Integration
# ===========================

@receiver(post_save, sender=Match)
def sync_match_to_profile_history(sender, instance, created, **kwargs):
    """
    Create user profile Match records when tournament matches complete.
    This populates the match history section on user profiles.
    
    Triggers:
    - When match state changes to COMPLETED
    - Creates Match records for both participants (if they are individual users)
    
    Note: This is for individual player tournaments. Team tournaments may need
    different logic to create match records for all team members.
    """
    # Only sync completed matches
    if instance.state != Match.COMPLETED:
        return
    
    # Skip if no winner (shouldn't happen but safety check)
    if not instance.winner_id:
        return
    
    try:
        from apps.user_profile.models import Match as ProfileMatch
    except ImportError:
        # ProfileMatch model not yet implemented
        return
    from django.contrib.auth import get_user_model
    User = get_user_model()
    
    # Determine if this is a user-based or team-based tournament
    # For now, we'll assume participant IDs could be user IDs
    # A more robust solution would check tournament.participation_type
    
    participant_ids = []
    if instance.participant1_id:
        participant_ids.append(instance.participant1_id)
    if instance.participant2_id:
        participant_ids.append(instance.participant2_id)
    
    # Try to find users with these IDs
    for participant_id in participant_ids:
        try:
            user = User.objects.get(id=participant_id)
            
            # Determine result for this user
            if instance.winner_id == participant_id:
                result = 'win'
                score = instance.participant1_score if participant_id == instance.participant1_id else instance.participant2_score
                opponent_score = instance.participant2_score if participant_id == instance.participant1_id else instance.participant1_score
            else:
                result = 'loss'
                score = instance.participant1_score if participant_id == instance.participant1_id else instance.participant2_score
                opponent_score = instance.participant2_score if participant_id == instance.participant1_id else instance.participant1_score
            
            # Determine opponent name
            if participant_id == instance.participant1_id:
                opponent = instance.participant2_name or f"Player {instance.participant2_id}"
            else:
                opponent = instance.participant1_name or f"Player {instance.participant1_id}"
            
            # Create or update profile match record
            ProfileMatch.objects.update_or_create(
                user=user,
                context={
                    'tournament_id': instance.tournament.id,
                    'match_id': instance.id,
                    'round': instance.round_number,
                    'match_number': instance.match_number,
                },
                defaults={
                    'game_name': instance.tournament.game or 'Unknown',
                    'mode': 'Tournament',
                    'result': result,
                    'score': f'{score}-{opponent_score}',
                    'opponent': opponent,
                    'duration_minutes': None,  # Could calculate if we track match start/end times
                    'match_date': instance.updated_at,  # Use match completion time
                }
            )
            
            logger.info(
                f"Synced match to profile: user_id={user.id}, match_id={instance.id}, "
                f"result={result}, tournament={instance.tournament.name}"
            )
            
        except User.DoesNotExist:
            # Participant is not a user (probably a team), skip
            logger.debug(
                f"Skipping match sync for participant {participant_id} - not a user"
            )
            continue
    
    # Also check and award tournament achievements
    try:
        from apps.user_profile.services.achievement_service import check_tournament_achievements
        
        # Award achievements to winner
        try:
            winner_user = User.objects.get(id=instance.winner_id)
            check_tournament_achievements(winner_user)
        except User.DoesNotExist:
            pass
        
    except ImportError:
        logger.debug("Achievement service not available for match completion")


# ===========================
# Form Response to Registration Conversion
# ===========================

@receiver(post_save, sender=FormResponse)
def convert_form_response_to_registration(sender, instance, created, **kwargs):
    """
    Convert FormResponse to Registration record for solo tournaments.
    
    When a FormResponse is marked as 'submitted', create a corresponding
    Registration record for solo tournaments to integrate with the existing
    tournament management system.
    """
    # Only process submitted responses
    if instance.status != 'submitted':
        return
    
    # Skip if already converted (check if registration exists)
    from apps.tournaments.models.registration import Registration
    existing_registration = Registration.objects.filter(
        tournament=instance.tournament,
        user=instance.user,
        is_deleted=False
    ).exclude(status__in=[Registration.CANCELLED, Registration.REJECTED]).first()
    
    if existing_registration:
        logger.debug(f"Registration already exists for FormResponse {instance.id}")
        return
    
    # Only convert for solo tournaments (team tournaments should use different flow)
    if instance.tournament.participation_type != 'solo':
        logger.debug(f"Skipping FormResponse conversion for non-solo tournament: {instance.tournament.participation_type}")
        return
    
    try:
        # Create registration record
        registration = Registration.objects.create(
            tournament=instance.tournament,
            user=instance.user,
            registration_data=instance.response_data,
            status=Registration.CONFIRMED,  # Auto-confirm solo registrations
            current_step=100,  # Mark as completed
            time_spent_seconds=instance.submission_duration or 0,
            completion_percentage=100.0
        )
        
        logger.info(
            f"Converted FormResponse to Registration: form_response_id={instance.id}, "
            f"registration_id={registration.id}, tournament='{instance.tournament.name}', "
            f"user_id={instance.user.id}"
        )
        
    except Exception as e:
        logger.error(
            f"Failed to convert FormResponse to Registration: form_response_id={instance.id}, "
            f"error='{str(e)}'"
        )


@receiver(pre_save, sender='tournaments.Match', dispatch_uid='tournaments_group_result_lock')
def refuse_group_result_change_after_playoff_draw(sender, instance, raw=False, **kwargs):
    """The playoffs were drawn from these results, whichever tool is writing them."""
    if raw:
        return
    from django.core.exceptions import ValidationError
    from apps.tournaments.services.match_service import MatchService
    locked = MatchService.group_result_change_block_reason(instance)
    if locked:
        raise ValidationError(locked)
