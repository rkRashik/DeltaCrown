"""
Tournament models package.

Source Documents:
- Documents/Planning/PART_2.1_ARCHITECTURE_FOUNDATIONS.md (Section 4.1)
- Documents/Planning/PART_3.1_DATABASE_DESIGN_ERD.md (Section 3, 4)
- Documents/ExecutionPlan/Core/01_ARCHITECTURE_DECISIONS.md (ADR-003, ADR-004)

Exports all tournament-related models for easy importing.
"""

from .tournament import (
    Tournament,
    CustomField,
    TournamentVersion,
)
# Game is the canonical model from games app.
# Re-exported here for backward compatibility so existing imports
# like `from apps.tournaments.models import Game` still work.
from apps.games.models.game import Game
from .template import (
    TournamentTemplate,  # Full implementation (Module 2.3)
)
from .registration import (
    Registration,  # Full implementation (Module 1.3)
    Payment,       # Full implementation (Module 1.3)
)
from .team_invitation import (
    TournamentTeamInvitation,  # Tournament organizer invites teams
)
from .payment_verification import (
    PaymentVerification,  # Payment proof submission (Module 3.x)
)
# Phase 6: Bracket models moved to apps.brackets — re-export for backward compat
from apps.brackets.models import (
    Bracket,       # Canonical: apps.brackets.models
    BracketNode,   # Canonical: apps.brackets.models
)
from .match import (
    Match,    # Full implementation (Module 1.4)
)
from .security import (
    AuditLog,  # Full implementation (Module 2.4)
)
from .result import (
    TournamentResult,  # Module 5.1: Winner Determination
)
from .prize import (
    PrizeTransaction,  # Module 5.2: Prize Payouts & Reconciliation
)
from .certificate import (
    Certificate,  # Module 5.3: Certificates & Achievement Proofs
)
from .result_submission import (
    MatchResultSubmission,  # Phase 6, Epic 6.1: Match result submissions
    ResultVerificationLog,  # Phase 6, Epic 6.4: Result verification audit trail
)
from .dispute import (
    DisputeRecord,  # Phase 6, Epic 6.2: Dispute records
    DisputeEvidence,  # Phase 6, Epic 6.2: Evidence attached to disputes
    DisputeNote,  # Lightweight dispute review timeline notes
)
# Backwards-compatibility: older code/tests import `Dispute`.
# Provide an alias to the newer `DisputeRecord` model.
from .dispute import DisputeRecord as Dispute
from .payment_config import (
    TournamentPaymentMethod,  # Detailed payment method configuration
)
from .staff import (
    TournamentStaffRole,  # Staff role definitions with permissions
    StaffPermissionChecker,  # Utility for permission checking
)
from .staffing import (
    StaffRole,  # Phase 7 Epic 7.3: Capability-based staff roles
    TournamentStaffAssignment,  # Phase 7 Epic 7.3: Per-tournament staff assignments
    MatchRefereeAssignment,  # Phase 7 Epic 7.3: Per-match referee assignments
)
from .match_ops import (
    MatchOperationLog,  # Phase 7 Epic 7.4: Match operations audit log
    MatchModeratorNote,  # Phase 7 Epic 7.4: Staff/referee notes on matches
)
from .announcement import (
    TournamentAnnouncement,  # Tournament announcements for participants
)
from .join_link import TournamentJoinLink  # CL-02 Quick Join links
from .competition import ExternalRoom, PoolDraw  # CL-03 pools and in-game rooms
from .group import (
    Group,  # Group stage groups
    GroupStanding,  # Group standings tracking
    GroupStage,  # Epic 3.2: Group stage management
)
from .stage import (
    TournamentStage,  # Epic 3.4: Multi-stage tournament phases
)
from .lobby import (
    TournamentLobby,  # Tournament lobby/participant hub
    CheckIn,  # Check-in tracking
)
from .form_template import (
    RegistrationFormTemplate,  # Dynamic form templates
    TournamentRegistrationForm,  # Per-tournament form config
    FormResponse,  # Registration submissions
)
# NOTE: TemplateRating, RatingHelpful, Dispute (legacy), LobbyAnnouncement, TournamentStaff removed — Phase 1 cleanup
from .webhooks import (
    FormWebhook,  # Webhook configurations
    WebhookDelivery,  # Webhook delivery tracking
)
from .form_configuration import (
    TournamentFormConfiguration,  # Tournament registration form configuration
)
from .permission_request import (
    TeamRegistrationPermissionRequest,  # Team registration permission requests
)
from .bracket_edit_log import (
    BracketEditLog,  # Epic 3.3: Bracket editor audit log
)
from .smart_registration import (
    RegistrationQuestion,  # Phase 5: Dynamic registration questions
    RegistrationDraft,  # Phase 5: Draft persistence
    RegistrationAnswer,  # Phase 5: Question answers
    RegistrationRule,  # Phase 5: Auto-approval rules
)
from .sponsor import (
    TournamentSponsor,  # Hub Resources: Sponsor showcase
)
from .prize_claim import (
    PrizeClaim,  # Hub Bounty Board: Prize claim workflow
)
from .emergency_sub import (
    EmergencySubRequest,  # TOC Sprint 3: Emergency substitution requests
)
from .free_agent import (
    FreeAgentRegistration,  # TOC Sprint 3: Free Agent / LFG pool
)
from .bounty import (
    TournamentBounty,  # TOC Sprint 4: Custom bounties & special prizes
)
from .kyc import (
    KYCSubmission,  # TOC Sprint 4: KYC identity verification
)
from .qualifier_pipeline import (
    QualifierPipeline,  # TOC Sprint 5: Multi-wave qualifier pipelines
    PipelineStage,      # TOC Sprint 5: Pipeline stage definition
    PromotionRule,       # TOC Sprint 5: Stage-to-stage promotion rules
)
from .match_operations import (
    RescheduleRequest,      # TOC Sprint 6: Match reschedule requests
    MatchMedia,             # TOC Sprint 6: Match media/evidence uploads
    BroadcastStation,       # TOC Sprint 6: Broadcast station assignment
    MatchServerSelection,   # TOC Sprint 6: Server selection for matches
    MatchCenterConfig,      # TOC Sprint 29: Public Match Center presentation config
)
from .game_config import (
    GameMatchConfig,    # TOC Sprint 8: Game match format & scoring config
    MapPoolEntry,       # TOC Sprint 8: Map pool entries with ordering
    MatchVetoSession,   # TOC Sprint 8: Ban/pick veto sessions
    ServerRegion,       # TOC Sprint 8: Server region management
    RulebookVersion,    # TOC Sprint 8: Versioned rulebook with publish flow
    RulebookConsent,    # TOC Sprint 8: User consent to rulebook versions
    BRScoringMatrix,    # TOC Sprint 8: Battle Royale scoring matrix
)
from .stats_certs import (
    CertificateTemplate,  # TOC Sprint 9: Certificate HTML template
    CertificateRecord,    # TOC Sprint 9: Issued certificate records
    ProfileTrophy,        # TOC Sprint 9: Trophy/achievement definitions
    UserTrophy,           # TOC Sprint 9: Awarded user trophies
    TrustEvent,           # TOC Sprint 9: Player Trust Index events
)
from .discord_webhook_log import (
    DiscordWebhookLog,    # Discord webhook delivery log (rolling 50 entries)
)
from .hub_support_ticket import (
    HubSupportTicket,  # Hub support/dispute tickets for participant history
)
from .match_player_stats import (
    MatchPlayerStat,      # Per-player aggregated match stats (kills, ACS, etc.)
    MatchMapPlayerStat,   # Per-player per-map stats within a series
)
from .fan_prediction_vote import (
    TournamentFanPredictionVote,  # Detail widgets: fan prediction votes
)
from .result_ingestion import (
    MatchIntegrityCheck,  # Phase 5: Automated API vs manual score comparison
)
from .hosting_config import (
    TournamentHostingConfig,  # Admin-configurable hosting fee & pricing config
    PromoType,                # Promotion type choices enum
)
from .hosting_fee_payment import TournamentHostingFeePayment
from .clip import (
    GoogleDriveConnection,
    TournamentClipSettings,
    ClipSubmission,
)

__all__ = [
    'Game',
    'Tournament',
    'CustomField',
    'TournamentVersion',
    'TournamentTemplate',
    'Registration',
    'Payment',
    'TournamentTeamInvitation',
    'PaymentVerification',
    'Bracket',
    'BracketNode',
    'Match',
    'AuditLog',
    'TournamentResult',
    'PrizeTransaction',
    'Certificate',
    'TournamentPaymentMethod',
    'TournamentStaffRole',
    'StaffPermissionChecker',
    'TournamentAnnouncement',
    'TournamentJoinLink',
    'PoolDraw',
    'ExternalRoom',
    'Group',
    'GroupStanding',
    'GroupStage',
    'TournamentStage',
    'TournamentLobby',
    'CheckIn',
    'RegistrationFormTemplate',
    'TournamentRegistrationForm',
    'FormResponse',
    'FormWebhook',
    'WebhookDelivery',
    'TournamentFormConfiguration',
    'TeamRegistrationPermissionRequest',
    'BracketEditLog',
    'RegistrationQuestion',
    'RegistrationDraft',
    'RegistrationAnswer',
    'RegistrationRule',
    'MatchResultSubmission',
    'ResultVerificationLog',
    'DisputeRecord',
    'DisputeEvidence',
    'DisputeNote',
    'Dispute',
    # Phase 7 Epic 7.3: Staff & Referee System
    'StaffRole',
    'TournamentStaffAssignment',
    'MatchRefereeAssignment',
    # Phase 7 Epic 7.4: Match Operations Command Center
    'MatchOperationLog',
    'MatchModeratorNote',
    # Hub Expansion: Resources & Bounty Board
    'TournamentSponsor',
    'PrizeClaim',
    # TOC Sprint 3: Advanced Participant Features
    'EmergencySubRequest',
    'FreeAgentRegistration',
    # TOC Sprint 4: Financial Operations
    'TournamentBounty',
    'KYCSubmission',
    # TOC Sprint 5: Competition Engine — Qualifier Pipelines
    'QualifierPipeline',
    'PipelineStage',
    'PromotionRule',
    # TOC Sprint 6: Match Operations
    'RescheduleRequest',
    'MatchMedia',
    'BroadcastStation',
    'MatchServerSelection',
    'MatchCenterConfig',
    # TOC Sprint 8: Configuration & Communications
    'GameMatchConfig',
    'MapPoolEntry',
    'MatchVetoSession',
    'ServerRegion',
    'RulebookVersion',
    'RulebookConsent',
    'BRScoringMatrix',
    # TOC Sprint 9: Stats, Certificates & Trust Index
    'CertificateTemplate',
    'CertificateRecord',
    'ProfileTrophy',
    'UserTrophy',
    'TrustEvent',
    # Discord Webhook Delivery Log
    'DiscordWebhookLog',
    # Hub Support / Dispute Tickets
    'HubSupportTicket',
    # Match Player Statistics
    'MatchPlayerStat',
    'MatchMapPlayerStat',
    # Detail fan prediction voting
    'TournamentFanPredictionVote',
    # Phase 5: Automated Result Ingestion
    'MatchIntegrityCheck',
    # Hosting & Pricing Configuration (admin-controlled)
    'TournamentHostingConfig',
    'TournamentHostingFeePayment',
    # Share Clips (Google Drive gameplay clip submissions)
    'GoogleDriveConnection',
    'TournamentClipSettings',
    'ClipSubmission',
]
