"""
Django Admin interfaces for Match and Dispute models (Module 1.4)

⚠️ LEGACY: This Django admin customization is DEPRECATED as of Phase 7, Epic 7.6.
The new Organizer Console (Phase 7, Epics 7.1-7.6) provides a superior UX for:
- Match Operations Command Center (Epic 7.4): Real-time match control, operations dashboard
- Results Inbox & Queue Management (Epic 7.1): Result review and approval workflows
- Dispute Resolution Module (Phase 6, Epic 6.5): Advanced dispute handling

This file is retained ONLY for:
1. Emergency administrative access (super admin use only)
2. Backward compatibility during Phase 7 transition
3. Data inspection/debugging (not end-user workflows)

SCHEDULED FOR REMOVAL: Phase 8+
REPLACEMENT: Organizer Console (Epics 7.1, 7.4) + Dispute Resolution UI (Epic 6.5)

Source Documents:
- Documents/Planning/PART_4.3_TOURNAMENT_MANAGEMENT_SCREENS.md (Admin UI requirements)
- Documents/Planning/PART_2.2_SERVICES_INTEGRATION.md (Admin integration patterns)
- Documents/ExecutionPlan/Core/01_ARCHITECTURE_DECISIONS.md (ADR-001: Service layer)

Admin Features:
- MatchAdmin: List filters, search, state transitions, bulk actions
- DisputeAdmin: Dispute management, resolution, escalation
- All actions use MatchService (ADR-001)
"""

from django.contrib import admin
from unfold.admin import ModelAdmin, TabularInline
from unfold.decorators import display
from django.utils.html import format_html
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.contrib import messages
from django.db.models import QuerySet
from django.http import HttpRequest

from apps.tournaments.models import Match
from apps.tournaments.services.match_service import MatchService


# ===========================
# Match Admin
# ===========================

class TournamentListFilter(admin.RelatedFieldListFilter):
    """Tournament filter whose labels ("Name (Game)") load every game in one query, not one per tournament."""

    def field_choices(self, field, request, model_admin):
        return [(t.pk, str(t)) for t in field.related_model._default_manager.select_related("game").order_by("-tournament_start")]


@admin.register(Match)
class MatchAdmin(ModelAdmin):
    """
    Admin interface for Match model with state management.
    
    Features:
    - List filters by state, tournament, round
    - Search by participant names
    - Bulk actions for state transitions
    - Inline actions using MatchService
    - Read-only fields for audit trail
    """
    
    list_display = [
        'id',
        'tournament_link',
        'round_match_display',
        'participants_display',
        'score_display',
        'state_badge',
        'scheduled_time',
        'check_in_status',
        'created_at',
    ]
    
    list_filter = [
        'state',
        ('tournament', TournamentListFilter),
        'round_number',
        'scheduled_time',
        'is_deleted',
    ]
    
    search_fields = [
        'participant1_name',
        'participant2_name',
        'tournament__name',
    ]
    
    readonly_fields = [
        'id',
        'created_at',
        'updated_at',
        'started_at',
        'completed_at',
        'deleted_at',
        'deleted_by',
    ]
    autocomplete_fields = ['tournament', 'bracket']
    list_per_page = 25

    def get_queryset(self, request):
        """Optimize queryset with select_related for FK fields used in list_display."""
        return super().get_queryset(request).select_related(
            'tournament__game', 'bracket', 'deleted_by'
        )

    fieldsets = (
        (_('Match Identification'), {
            'fields': (
                'id',
                'tournament',
                'bracket',
                'round_number',
                'match_number',
            )
        }),
        (_('Participants'), {
            'fields': (
                'participant1_id',
                'participant1_name',
                'participant2_id',
                'participant2_name',
            )
        }),
        (_('Match State'), {
            'fields': (
                'state',
                'participant1_score',
                'participant2_score',
                'winner_id',
                'loser_id',
            )
        }),
        (_('Scheduling'), {
            'fields': (
                'scheduled_time',
                'check_in_deadline',
                'participant1_checked_in',
                'participant2_checked_in',
            )
        }),
        (_('Match Details'), {
            'fields': (
                'lobby_info',
                'stream_url',
            ),
            'classes': ('collapse',),
        }),
        (_('Timestamps'), {
            'fields': (
                'created_at',
                'updated_at',
                'started_at',
                'completed_at',
            ),
            'classes': ('collapse',),
        }),
        (_('Soft Delete'), {
            'fields': (
                'is_deleted',
                'deleted_at',
                'deleted_by',
            ),
            'classes': ('collapse',),
        }),
    )
    
    actions = [
        'bulk_transition_to_live',
        'bulk_cancel_matches',
        'bulk_export_match_list',
    ]
    
    # ===========================
    # Custom Display Methods
    # ===========================
    
    @admin.display(description='Tournament', ordering='tournament__name')
    def tournament_link(self, obj):
        """Display tournament with admin link"""
        url = reverse('admin:tournaments_tournament_change', args=[obj.tournament.id])
        return format_html('<a href="{}">{}</a>', url, obj.tournament.name)
    
    @admin.display(description='Round / Match')
    def round_match_display(self, obj):
        """Display round and match number"""
        return f"R{obj.round_number} / M{obj.match_number}"
    
    @admin.display(description='Participants')
    def participants_display(self, obj):
        """Display both participants"""
        p1 = obj.participant1_name or f"ID:{obj.participant1_id}" if obj.participant1_id else "TBD"
        p2 = obj.participant2_name or f"ID:{obj.participant2_id}" if obj.participant2_id else "TBD"
        return f"{p1} vs {p2}"
    
    @admin.display(description='Score')
    def score_display(self, obj):
        """Display match score with winner highlight"""
        if obj.state in [Match.COMPLETED, Match.PENDING_RESULT]:
            score = f"{obj.participant1_score} - {obj.participant2_score}"
            if obj.winner_id:
                winner_name = obj.participant1_name if obj.winner_id == obj.participant1_id else obj.participant2_name
                return format_html(
                    '<strong>{}</strong><br><small>Winner: {}</small>',
                    score,
                    winner_name
                )
            return score
        return "-"
    
    @display(
        description='State',
        ordering='state',
        label={
            'scheduled': 'secondary',
            'check_in': 'info',
            'ready': 'primary',
            'live': 'success',
            'pending_result': 'warning',
            'completed': 'success',
            'disputed': 'danger',
            'forfeit': 'warning',
            'cancelled': 'secondary',
        },
    )
    def state_badge(self, obj):
        """Display state with Unfold color-coded label badge."""
        return obj.state
    
    @admin.display(description='Check-in', boolean=True)
    def check_in_status(self, obj):
        """Display check-in status"""
        if obj.state in [Match.SCHEDULED, Match.CHECK_IN]:
            return obj.is_both_checked_in
        return None  # Not applicable
    
    # ===========================
    # Bulk Actions
    # ===========================
    
    @admin.action(description='Start selected matches (→ LIVE)')
    def bulk_transition_to_live(self, request: HttpRequest, queryset: QuerySet):
        """Bulk transition matches to LIVE state"""
        success_count = 0
        error_count = 0
        
        for match in queryset:
            try:
                MatchService.transition_to_live(match)
                success_count += 1
            except Exception as e:
                error_count += 1
                self.message_user(
                    request,
                    f"Failed to start match {match.id}: {str(e)}",
                    level=messages.ERROR
                )
        
        if success_count > 0:
            self.message_user(
                request,
                f"Successfully started {success_count} match(es)",
                level=messages.SUCCESS
            )
    
    @admin.action(description='Cancel selected matches')
    def bulk_cancel_matches(self, request: HttpRequest, queryset: QuerySet):
        """Bulk cancel matches"""
        success_count = 0
        
        for match in queryset:
            try:
                MatchService.cancel_match(
                    match=match,
                    reason="Cancelled by admin",
                    cancelled_by_id=request.user.id
                )
                success_count += 1
            except Exception as e:
                self.message_user(
                    request,
                    f"Failed to cancel match {match.id}: {str(e)}",
                    level=messages.ERROR
                )
        
        if success_count > 0:
            self.message_user(
                request,
                f"Successfully cancelled {success_count} match(es)",
                level=messages.SUCCESS
            )
    
    @admin.action(description='Export match list (CSV)')
    def bulk_export_match_list(self, request: HttpRequest, queryset: QuerySet):
        """Export selected matches to CSV"""
        import csv
        from django.http import HttpResponse
        
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="matches.csv"'
        
        writer = csv.writer(response)
        writer.writerow([
            'ID', 'Tournament', 'Round', 'Match', 'Participant 1', 'Participant 2',
            'Score', 'State', 'Scheduled Time', 'Completed Time'
        ])
        
        for match in queryset:
            writer.writerow([
                match.id,
                match.tournament.name,
                match.round_number,
                match.match_number,
                match.participant1_name or match.participant1_id,
                match.participant2_name or match.participant2_id,
                f"{match.participant1_score}-{match.participant2_score}",
                match.get_state_display(),
                match.scheduled_time,
                match.completed_at,
            ])
        
        return response


# Legacy DisputeAdmin removed — Phase 1 cleanup. Use DisputeRecord admin instead.


# ---------------------------------------------------------------------------
# Phase 5: MatchIntegrityCheck admin
# ---------------------------------------------------------------------------

from apps.tournaments.models.result_ingestion import MatchIntegrityCheck


@admin.register(MatchIntegrityCheck)
class MatchIntegrityCheckAdmin(ModelAdmin):
    list_display = ['match', 'source', 'status', 'fetched_at', 'reviewed_by']
    list_filter = ['status', 'source']
    search_fields = ['match__participant1_name', 'match__participant2_name']
    readonly_fields = [
        'id', 'match', 'manual_payload', 'api_payload', 'diff',
        'source', 'status', 'fetched_at', 'created_at', 'updated_at',
    ]
    ordering = ['-created_at']


# ---------------------------------------------------------------------------
# DisputeRecord admin (replaces legacy DisputeAdmin)
# ---------------------------------------------------------------------------

from apps.tournaments.models.dispute import DisputeRecord, DisputeEvidence, DisputeNote


class DisputeEvidenceInline(TabularInline):
    model = DisputeEvidence
    extra = 0
    readonly_fields = ['uploaded_by', 'created_at']
    fields = ['evidence_type', 'url', 'evidence_file', 'notes', 'uploaded_by', 'created_at']


class DisputeNoteInline(TabularInline):
    model = DisputeNote
    extra = 0
    readonly_fields = ['author', 'created_at']
    fields = ['visibility', 'body', 'author', 'created_at']


@admin.register(DisputeRecord)
class DisputeRecordAdmin(ModelAdmin):
    list_display = ['id', 'submission', 'status', 'reason_code', 'opened_by_user', 'opened_at', 'resolved_at']
    list_filter = ['status', 'reason_code', 'flagged_by_system']
    search_fields = ['description', 'resolution_notes', 'opened_by_user__username']
    readonly_fields = ['id', 'opened_at', 'updated_at']
    list_select_related = ['submission', 'opened_by_user', 'resolved_by_user']
    ordering = ['-opened_at']
    inlines = [DisputeEvidenceInline, DisputeNoteInline]
    fieldsets = (
        (None, {
            'fields': ('submission', 'status', 'reason_code', 'flagged_by_system'),
        }),
        ('Parties', {
            'fields': ('opened_by_user', 'opened_by_team_id', 'resolved_by_user'),
        }),
        ('Details', {
            'fields': ('description', 'resolution_notes'),
        }),
        ('Timestamps', {
            'fields': ('id', 'opened_at', 'updated_at', 'resolved_at', 'escalated_at'),
        }),
    )
