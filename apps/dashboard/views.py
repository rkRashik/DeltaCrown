from __future__ import annotations

from deltacrown.branding import brand_copy
from datetime import datetime, timedelta
import mimetypes
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import quote

from django.apps import apps
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured
from django.db import models
from django.db.models import Case, Count, Q, Sum, When
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from .forms import MyMatchesFilterForm
from .helpers import (
    _safe_model, _safe_qs, _safe_int,
    _build_game_lookup, _ts, _img_url, _avatar_fallback,
)

from django.utils.timesince import timesince as _timesince
from django.views.decorators.http import require_POST

logger = __import__("logging").getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════
# MATCH FILTERING (legacy — kept for /my/matches/ route)
# ═══════════════════════════════════════════════════════════════════════════

def _filter_matches_for_user(user, form: MyMatchesFilterForm):
    if not hasattr(form, "cleaned_data") or form.cleaned_data is None:
        form.is_valid()
    if not hasattr(form, "cleaned_data"):
        form.cleaned_data = {}
    # Tournament Match model is unavailable in vNext
    return None, [], []


@login_required
def my_matches_view(request: HttpRequest) -> HttpResponse:
    form = MyMatchesFilterForm(request.GET or None)
    form.is_valid()
    context = {"form": form, "matches": [], "team_fields": [], "tchoices": []}
    return render(request, "dashboard/my_matches.html", context)


# ═══════════════════════════════════════════════════════════════════════════
# MAIN DASHBOARD — COMPREHENSIVE COMMAND CENTER
# ═══════════════════════════════════════════════════════════════════════════


@login_required
def competitive_hub_view(request: HttpRequest) -> HttpResponse:
    """DeltaCrown competitive hub.

    Pre-fetches everything the page needs to render its first paint:
    identity card, wallet ledger, primary team, captain authority,
    available teams + games for the create modals.  All grids hydrate
    via /api/v1/* after DOMContentLoaded.
    """
    from django.db.models import Q
    from apps.organizations.models import TeamMembership

    user = request.user

    # ── 1. Memberships (authority + non-authority) in one query ──
    memberships = list(
        TeamMembership.objects
        .filter(user=user, status='ACTIVE')
        .select_related('team')
        .order_by('id')
    )
    authority_membership = next(
        (
            m for m in memberships
            if m.team and (
                m.role in ('OWNER', 'MANAGER') or getattr(m, 'is_tournament_captain', False)
            )
        ),
        None,
    )

    if not memberships:
        user_state = 'SOLO'
    elif authority_membership is not None:
        user_state = 'TEAM_CAPTAIN'
    else:
        user_state = 'TEAM_MEMBER'

    # ── 2. Primary team for the hero / identity card ──
    primary = authority_membership or (memberships[0] if memberships else None)
    primary_team = None
    if primary and primary.team:
        t = primary.team
        primary_team = {
            'id': t.pk,
            'name': t.name,
            'slug': getattr(t, 'slug', '') or '',
            'tag': getattr(t, 'tag', '') or '',
            'game_id': primary.game_id,
            'role': primary.role,
            'is_captain': bool(getattr(primary, 'is_tournament_captain', False)),
            'can_issue': bool(primary.role in ('OWNER', 'MANAGER') or getattr(primary, 'is_tournament_captain', False)),
        }

    # ── 3. Identity card ──
    profile = getattr(user, 'profile', None)
    display_name = (
        getattr(profile, 'display_name', '') or
        user.get_full_name() or
        user.username
    )
    avatar_url = ''
    try:
        avatar = getattr(profile, 'avatar', None) if profile else None
        if avatar and getattr(avatar, 'url', None):
            avatar_url = avatar.url
    except Exception:
        avatar_url = ''
    identity = {
        'name': primary_team['name'] if primary_team else display_name,
        'display_name': display_name,
        'username': user.username,
        'avatar_url': avatar_url,
        'role_label': (
            f"{primary_team['role'].title()}" if primary_team
            else 'Playing solo'
        ),
    }

    # ── 4. Wallet snapshot ──
    wallet_snapshot = {
        'cached_balance': 0,
        'pending_balance': 0,
        'escrow_locked_dc': 0,
        'has_wallet': False,
    }
    try:
        from apps.economy.models import DeltaCrownWallet, DeltaCrownTransaction
        wallet = DeltaCrownWallet.objects.filter(profile=profile).first() if profile else None
        if wallet:
            wallet_snapshot['cached_balance'] = int(wallet.cached_balance or 0)
            wallet_snapshot['pending_balance'] = int(wallet.pending_balance or 0)
            wallet_snapshot['has_wallet'] = True
            locked = (
                DeltaCrownTransaction.objects
                .filter(wallet=wallet, reason=DeltaCrownTransaction.Reason.ESCROW_LOCK, tournament_id__isnull=True)
                .order_by()
                .values_list('amount', flat=True)
            )
            refunded = (
                DeltaCrownTransaction.objects
                .filter(wallet=wallet, reason=DeltaCrownTransaction.Reason.ESCROW_REFUND, tournament_id__isnull=True)
                .order_by()
                .values_list('amount', flat=True)
            )
            wallet_snapshot['escrow_locked_dc'] = abs(sum(locked)) - sum(refunded)
    except Exception:
        pass

    # ── 5. Teams the user has authority on (for create modals) ──
    all_teams = []
    my_teams = []
    for m in memberships:
        if not m.team:
            continue
        can_issue = m.role in ('OWNER', 'MANAGER') or getattr(m, 'is_tournament_captain', False)
        team_payload = {
            'id': m.team.pk,
            'name': m.team.name,
            'slug': getattr(m.team, 'slug', '') or '',
            'tag': getattr(m.team, 'tag', '') or '',
            'game_id': m.game_id,
            'role': m.role,
            'is_captain': bool(getattr(m, 'is_tournament_captain', False)),
            'can_issue': bool(can_issue),
        }
        all_teams.append(team_payload)
        if not can_issue:
            continue
        my_teams.append(team_payload)

    # ── 6. Active games ──
    games = []
    try:
        Game = _safe_model('games.Game')
        if Game:
            def _media_url(field):
                try:
                    return field.url if field and getattr(field, 'url', None) else ''
                except Exception:
                    return ''

            for g in Game.objects.filter(is_active=True).only('id', 'display_name', 'short_code', 'slug', 'icon', 'logo'):
                games.append({
                    'id': g.pk,
                    'name': getattr(g, 'display_name', '') or g.short_code or '',
                    'short_code': g.short_code or '',
                    'slug': getattr(g, 'slug', '') or '',
                    'icon_url': _media_url(getattr(g, 'icon', None)),
                    'logo_url': _media_url(getattr(g, 'logo', None)),
                })
    except Exception:
        games = []

    return render(request, "dashboard/competitive_hub.html", {
        "hub_context": {
            "user_state": user_state,
            "can_issue": user_state == 'TEAM_CAPTAIN',
            "identity": identity,
            "primary_team": primary_team,
            "wallet": wallet_snapshot,
            "all_teams": all_teams,
            "my_teams": my_teams,
            "games": games,
            "preferred_game_id": getattr(profile, 'primary_game_id', None) if profile else None,
        },
    })


def _active_team_ids_for_user(user) -> set[int]:
    if not user or not user.is_authenticated:
        return set()
    from apps.organizations.choices import MembershipStatus
    from apps.organizations.models import TeamMembership

    return set(
        TeamMembership.objects.filter(user=user, status=MembershipStatus.ACTIVE)
        .values_list("team_id", flat=True)
    )


def _require_team_access(user, *team_ids: int | None) -> None:
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return
    wanted = {team_id for team_id in team_ids if team_id}
    if not wanted or not (wanted & _active_team_ids_for_user(user)):
        raise Http404("Competitive operation not found.")


def _match_room_url(match) -> str | None:
    if not match or not getattr(match, "tournament_id", None):
        return None
    tournament = getattr(match, "tournament", None)
    if not tournament or not getattr(tournament, "slug", ""):
        return None
    try:
        return reverse("tournaments:match_room", kwargs={"slug": tournament.slug, "match_id": match.id})
    except NoReverseMatch:
        return None


def _safe_match_workflow(match) -> dict:
    lobby_info = getattr(match, "lobby_info", None)
    if not isinstance(lobby_info, dict):
        return {}
    workflow = lobby_info.get("match_lobby_workflow") or lobby_info.get("premium_lobby_workflow")
    return workflow if isinstance(workflow, dict) else {}


def _match_review_state(match, *, viewer_team_id: int | None = None) -> dict:
    if not match:
        return {
            "state": "missing",
            "label": "Match Room Pending",
            "description": "The linked Match Room is still being prepared.",
            "submission_count": 0,
            "open_dispute_count": 0,
            "viewer_has_submission": False,
        }

    workflow = _safe_match_workflow(match)
    result_status = str(workflow.get("result_status") or "").strip().lower() or None
    match_state = str(getattr(match, "state", "") or "").strip().lower()
    submissions = list(getattr(match, "result_submissions", []).all())

    open_dispute_count = 0
    for submission in submissions:
        for dispute in getattr(submission, "disputes", []).all():
            is_open = getattr(dispute, "is_open", None)
            if callable(is_open):
                open_dispute_count += 1 if is_open() else 0
            else:
                open_dispute_count += 1 if str(getattr(dispute, "status", "")).lower() in {"open", "under_review", "escalated"} else 0

    viewer_has_submission = bool(
        viewer_team_id
        and any(getattr(submission, "submitted_by_team_id", None) == viewer_team_id for submission in submissions)
    )

    if open_dispute_count or match_state == "disputed" or result_status in {"mismatch", "tie_pending_review", "admin_tie_pending_review"}:
        state = "under_review"
        label = "Under Review"
        description = "A result or proof issue is being reviewed. Admin-only notes stay private."
    elif match_state == "completed" or result_status in {"verified", "verified_draw", "admin_overridden", "admin_overridden_draw"}:
        state = "finalized"
        label = "Result Confirmed"
        description = "The Match Room result has been confirmed. Settlement status is shown separately."
    elif submissions:
        state = "viewer_submitted" if viewer_has_submission else "opponent_submitted"
        label = "Proof Under Review" if viewer_has_submission else "Result Submitted"
        description = "Proof/result data exists in the Match Room and is waiting for confirmation or review."
    elif match_state == "pending_result" or str(workflow.get("phase") or "").lower() == "results":
        state = "result_needed"
        label = "Submit Result in Match Room"
        description = "The Match Room is ready for result and proof submission."
    else:
        state = "room_ready"
        label = "Match Room Ready"
        description = "Use the linked Match Room for lobby details, proof, result submission, and disputes."

    return {
        "state": state,
        "label": label,
        "description": description,
        "match_state": match_state or None,
        "result_status": result_status,
        "submission_count": len(submissions),
        "open_dispute_count": open_dispute_count,
        "viewer_has_submission": viewer_has_submission,
    }


def _format_dt(value) -> str:
    if not value:
        return ""
    return timezone.localtime(value).strftime("%b %d, %Y %I:%M %p")


def _status_label(value: str | None) -> str:
    return str(value or "").replace("_", " ").title()


def _timeline_item(label: str, state: str = "pending", at=None, note: str = "") -> dict:
    return {
        "label": label,
        "state": state,
        "at": _format_dt(at),
        "note": note,
    }


def _admin_change_url(obj) -> str:
    try:
        return reverse(
            f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change",
            args=[obj.pk],
        )
    except Exception:
        return ""


def _file_url(file_field) -> str:
    try:
        return file_field.url if file_field else ""
    except Exception:
        return ""


def _mission_proof_file_url(proof) -> str:
    if not proof or not getattr(proof, "proof_file", None):
        return ""
    try:
        return reverse("dashboard:competitive_proof_file", args=[proof.pk])
    except Exception:
        return ""


def _can_view_mission_proof(user, proof) -> bool:
    if not user or not user.is_authenticated or not proof:
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    enrollment = getattr(proof, "enrollment", None)
    return bool(enrollment and enrollment.user_id == user.id)


def _can_view_match_submission_file(user, submission) -> bool:
    if not user or not user.is_authenticated or not submission:
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    if getattr(submission, "submitted_by_user_id", None) == user.id:
        return True
    from apps.common.media.policy import match_participant
    match = getattr(submission, "match", None)
    return bool(match and (match.tournament.organizer_id == user.pk or match_participant(user, match)))



def _can_view_dispute_evidence_file(user, evidence) -> bool:
    if not user or not user.is_authenticated or not evidence:
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    if getattr(evidence, "uploaded_by_id", None) == user.id:
        return True
    dispute = getattr(evidence, "dispute", None)
    if not dispute:
        return False
    if getattr(dispute, "opened_by_user_id", None) == user.id:
        return True
    return _can_view_match_submission_file(user, getattr(dispute, "submission", None))


def _can_view_match_media_file(user, media) -> bool:
    if not user or not user.is_authenticated or not media:
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    if getattr(media, "uploaded_by_id", None) == user.id:
        return True
    match = getattr(media, "match", None)
    if not match:
        return False
    from apps.common.media.policy import match_participant
    return match.tournament.organizer_id == user.pk or match_participant(user, match)



def _match_submission_file_url(submission) -> str:
    if not submission or not getattr(submission, "proof_screenshot", None):
        return ""
    try:
        return reverse("dashboard:competitive_match_proof_file", args=[submission.pk])
    except Exception:
        return ""


def _dispute_evidence_file_url(evidence) -> str:
    if not evidence or not getattr(evidence, "evidence_file", None):
        return ""
    try:
        return reverse("dashboard:competitive_dispute_evidence_file", args=[evidence.pk])
    except Exception:
        return ""


def _match_media_file_url(media) -> str:
    if not media or not getattr(media, "file", None):
        return ""
    try:
        return reverse("dashboard:competitive_match_media_file", args=[media.pk])
    except Exception:
        return ""


def _file_response_for_field(file_field, *, prefix: str) -> FileResponse:
    from apps.common.media.views import serve_blob
    return serve_blob(file_field)



def _can_add_dispute_note(user, dispute) -> bool:
    if not user or not user.is_authenticated or not dispute:
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    if getattr(dispute, "opened_by_user_id", None) == user.id:
        return True
    return _can_view_match_submission_file(user, getattr(dispute, "submission", None))


def _dispute_note_cards(dispute, *, staff_scope: bool) -> list[dict]:
    notes = getattr(dispute, "notes", None)
    if not notes:
        return []
    qs = notes.all()
    if not staff_scope:
        qs = qs.filter(visibility="participant_safe")
    return [
        {
            "author": note.author.get_username() if note.author_id else "System",
            "body": note.body,
            "visibility": _status_label(note.visibility),
            "created_at": _format_dt(note.created_at),
            "is_internal": note.visibility == "internal_staff",
        }
        for note in qs[:6]
    ]


def _match_dispute_notes(match, *, user) -> list[dict]:
    if not match:
        return []
    staff_scope = bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))
    notes: list[dict] = []
    for submission in getattr(match, "result_submissions", []).all():
        for dispute in getattr(submission, "disputes", []).all():
            notes.extend(_dispute_note_cards(dispute, staff_scope=staff_scope))
    return notes[:8]


def _submission_cards(submissions) -> list[dict]:
    cards = []
    for submission in submissions:
        team_name = getattr(getattr(submission, "team", None), "name", "") or ""
        if not team_name and getattr(submission, "submitted_by_team_id", None):
            team_name = f"Team #{submission.submitted_by_team_id}"
        uploaded_file_url = _match_submission_file_url(submission)
        cards.append({
            "team": team_name or "Submitted team",
            "status": _status_label(getattr(submission, "status", "")),
            "result": _status_label(getattr(submission, "result", "")),
            "score": getattr(submission, "score_details", None) or getattr(submission, "raw_result_payload", None) or {},
            "proof_url": getattr(submission, "evidence_url", "") or getattr(submission, "proof_screenshot_url", ""),
            "proof_file_url": uploaded_file_url,
            "submitted_at": _format_dt(getattr(submission, "created_at", None)),
        })
    return cards


def _competitive_review_groups(user, *, staff_scope: bool) -> list[dict]:
    groups: list[dict] = []
    team_ids = _active_team_ids_for_user(user)

    def add_group(label: str, accent: str, items: list[dict]) -> None:
        groups.append({
            "label": label,
            "accent": accent,
            "items": items,
            "count": len(items),
        })

    try:
        from apps.competition.models import Challenge

        items = []
        qs = Challenge.objects.filter(status="DISPUTED")
        if not staff_scope:
            qs = qs.filter(
                Q(challenger_team_id__in=team_ids) | Q(challenged_team_id__in=team_ids)
            )
        qs = qs.select_related("challenger_team", "challenged_team", "game").order_by("-updated_at")[:25]
        for showdown in qs:
            teams = " vs ".join(
                name for name in [
                    getattr(showdown.challenger_team, "name", ""),
                    getattr(showdown.challenged_team, "name", ""),
                ] if name
            )
            items.append({
                "type": "Showdown",
                "title": showdown.title or f"Showdown {showdown.reference_code}",
                "subject": teams or "Team match",
                "status": _status_label(showdown.status),
                "submitted_at": _format_dt(getattr(showdown, "updated_at", None)),
                "evidence": "Result conflict requires staff review.",
                "admin_url": _admin_change_url(showdown) if staff_scope else "",
                "detail_url": reverse("dashboard:competitive_showdown_detail", args=[showdown.pk]),
                "action_label": "Resolve in Admin",
            })
        add_group("Disputed Showdowns", "cyan", items)
    except Exception:
        logger.debug("Review workspace: Showdown query failed", exc_info=True)
        add_group("Disputed Showdowns", "cyan", [])

    try:
        from apps.contracts.models import ContractProofSubmission

        items = []
        statuses = ["PENDING_REVIEW"] if staff_scope else ["PENDING_REVIEW", "REJECTED"]
        qs = ContractProofSubmission.objects.filter(status__in=statuses)
        if not staff_scope:
            qs = qs.filter(enrollment__user=user)
        qs = qs.select_related("enrollment", "enrollment__template", "submitted_by").order_by("-submitted_at")[:50]
        for proof in qs:
            evidence_bits = []
            if proof.proof_url:
                evidence_bits.append("URL")
            if proof.proof_file:
                evidence_bits.append("file")
            items.append({
                "type": "Missions",
                "title": proof.enrollment.template.title,
                "subject": proof.submitted_by.get_username(),
                "status": _status_label(proof.status),
                "submitted_at": _format_dt(proof.submitted_at),
                "evidence": f"Proof submitted: {', '.join(evidence_bits) if evidence_bits else 'notes only'}",
                "proof_url": proof.proof_url,
                "proof_file_url": _mission_proof_file_url(proof),
                "admin_url": _admin_change_url(proof) if staff_scope else "",
                "detail_url": reverse("dashboard:competitive_mission_detail", args=[proof.enrollment_id]),
                "action_label": "Review Proof",
            })
        add_group("Pending Mission Proofs", "violet", items)
    except Exception:
        logger.debug("Review workspace: Mission proof query failed", exc_info=True)
        add_group("Pending Mission Proofs", "violet", [])

    try:
        from apps.competition.models import BountyClaim

        items = []
        qs = BountyClaim.objects.filter(status="PENDING")
        if not staff_scope:
            qs = qs.filter(
                Q(claiming_team_id__in=team_ids) | Q(bounty__issuer_team_id__in=team_ids)
            )
        qs = qs.select_related("bounty", "bounty__issuer_team", "claiming_team").order_by("-claimed_at")[:50]
        for claim in qs:
            subject = " vs ".join(
                name for name in [
                    getattr(claim.claiming_team, "name", ""),
                    getattr(claim.bounty.issuer_team, "name", ""),
                ] if name
            )
            items.append({
                "type": "Bounty",
                "title": getattr(claim.bounty, "title", "Bounty claim"),
                "subject": subject or "Claim review",
                "status": _status_label(claim.status),
                "submitted_at": _format_dt(claim.claimed_at),
                "evidence": "Claim evidence submitted." if claim.evidence_url else "Claim waiting for operator verification.",
                "proof_url": claim.evidence_url,
                "admin_url": _admin_change_url(claim) if staff_scope else "",
                "detail_url": reverse("dashboard:competitive_bounty_claim_detail", args=[claim.pk]),
                "action_label": "Verify Claim",
            })
        add_group("Pending Bounty Claims", "neon", items)
    except Exception:
        logger.debug("Review workspace: Bounty claim query failed", exc_info=True)
        add_group("Pending Bounty Claims", "neon", [])

    try:
        from apps.royale.models import RoyaleLobby

        items = []
        qs = RoyaleLobby.objects.filter(status__in=["SCORING"])
        if not staff_scope:
            qs = qs.filter(entries__user=user).distinct()
        qs = (
            qs.select_related("game")
              .annotate(_reserved_count=Count(
                  "entries",
                  filter=Q(entries__status__in=["RESERVED", "CONFIRMED", "SCORED", "NO_SHOW"]),
              ))
              .order_by("-scheduled_at")[:25]
        )
        for lobby in qs:
            reserved_count = getattr(lobby, "_reserved_count", None)
            items.append({
                "type": "Dropzone",
                "title": lobby.title,
                "subject": getattr(lobby.game, "display_name", "") or getattr(lobby.game, "name", ""),
                "status": _status_label(lobby.status),
                "submitted_at": _format_dt(lobby.scheduled_at),
                "evidence": f"{reserved_count if reserved_count is not None else lobby.reserved_count}/{lobby.slot_capacity} slots reserved; scores require operator review.",
                "admin_url": _admin_change_url(lobby) if staff_scope else "",
                "detail_url": reverse("dashboard:competitive_dropzone_lobby_detail", args=[lobby.pk]),
                "action_label": "Open Scoring",
            })
        add_group("Dropzone Scoring", "gold", items)
    except Exception:
        logger.debug("Review workspace: Dropzone query failed", exc_info=True)
        add_group("Dropzone Scoring", "gold", [])

    try:
        from apps.tournaments.models import DisputeRecord

        items = []
        qs = DisputeRecord.objects.filter(status__in=["open", "under_review", "escalated"])
        if not staff_scope:
            qs = qs.filter(
                Q(opened_by_user=user)
                | Q(opened_by_team_id__in=team_ids)
                | Q(submission__submitted_by_user=user)
                | Q(submission__submitted_by_team_id__in=team_ids)
            )
        qs = (
            qs.select_related(
                "submission",
                "submission__match",
                "submission__match__tournament",
                "opened_by_user",
            )
            .prefetch_related("notes")
            .order_by("-opened_at")[:25]
        )
        for dispute in qs:
            match = getattr(dispute.submission, "match", None)
            tournament = getattr(match, "tournament", None)
            detail_url = ""
            if match and tournament and getattr(tournament, "slug", ""):
                detail_url = _match_room_url(match) or ""
            items.append({
                "type": "Tournament",
                "title": getattr(tournament, "name", "") or "Match dispute",
                "subject": dispute.opened_by_user.get_username() if dispute.opened_by_user_id else "Opened dispute",
                "status": _status_label(dispute.status),
                "submitted_at": _format_dt(dispute.opened_at),
                "evidence": dispute.get_reason_code_display(),
                "admin_url": _admin_change_url(dispute) if staff_scope else "",
                "detail_url": detail_url,
                "action_label": "Review Dispute",
                "note_target": "tournament_dispute",
                "note_object_id": dispute.pk,
                "can_add_note": _can_add_dispute_note(user, dispute),
                "notes": _dispute_note_cards(dispute, staff_scope=staff_scope),
            })
        add_group("Tournament Match Disputes", "cyan", items)
    except Exception:
        logger.debug("Review workspace: tournament dispute query failed", exc_info=True)
        add_group("Tournament Match Disputes", "cyan", [])

    return groups


@login_required
def competitive_proof_file_view(request: HttpRequest, proof_id) -> HttpResponse:
    from apps.contracts.models import ContractProofSubmission

    proof = (
        ContractProofSubmission.objects.select_related("enrollment", "submitted_by")
        .filter(pk=proof_id)
        .first()
    )
    if not proof or not proof.proof_file:
        raise Http404("Proof file not found.")
    if not _can_view_mission_proof(request.user, proof):
        raise Http404("Proof file not found.")

    return _file_response_for_field(proof.proof_file, prefix=f"mission-proof-{proof.pk}")


@login_required
def competitive_match_proof_file_view(request: HttpRequest, submission_id) -> HttpResponse:
    from apps.tournaments.models import MatchResultSubmission

    submission = (
        MatchResultSubmission.objects.select_related("match", "submitted_by_user")
        .filter(pk=submission_id)
        .first()
    )
    if not submission or not submission.proof_screenshot:
        raise Http404("Proof file not found.")
    if not _can_view_match_submission_file(request.user, submission):
        raise Http404("Proof file not found.")
    return _file_response_for_field(
        submission.proof_screenshot,
        prefix=f"match-proof-{submission.pk}",
    )


@login_required
def competitive_dispute_evidence_file_view(request: HttpRequest, evidence_id) -> HttpResponse:
    from apps.tournaments.models import DisputeEvidence

    evidence = (
        DisputeEvidence.objects.select_related(
            "dispute",
            "dispute__submission",
            "dispute__submission__match",
            "uploaded_by",
        )
        .filter(pk=evidence_id)
        .first()
    )
    if not evidence or not evidence.evidence_file:
        raise Http404("Evidence file not found.")
    if not _can_view_dispute_evidence_file(request.user, evidence):
        raise Http404("Evidence file not found.")
    return _file_response_for_field(
        evidence.evidence_file,
        prefix=f"dispute-evidence-{evidence.pk}",
    )


@login_required
def competitive_match_media_file_view(request: HttpRequest, media_id) -> HttpResponse:
    from apps.tournaments.models import MatchMedia

    media = MatchMedia.objects.select_related("match").filter(pk=media_id).first()
    if not media or not media.file:
        raise Http404("Match media file not found.")
    if not _can_view_match_media_file(request.user, media):
        raise Http404("Match media file not found.")
    return _file_response_for_field(media.file, prefix=f"match-media-{media.pk}")


@login_required
def competitive_dispute_center_view(request: HttpRequest) -> HttpResponse:
    staff_scope = bool(request.user.is_staff or request.user.is_superuser)
    if request.method == "POST":
        item_type = (request.POST.get("item_type") or "").strip()
        note_body = (request.POST.get("note") or "").strip()
        visibility = (request.POST.get("visibility") or "participant_safe").strip()
        if item_type != "tournament_dispute" or not note_body:
            messages.error(request, "Could not add the dispute note.")
            return redirect("dashboard:competitive_dispute_center")
        if not staff_scope:
            visibility = "participant_safe"
        if visibility not in {"participant_safe", "internal_staff"}:
            visibility = "participant_safe"
        try:
            from apps.tournaments.models import DisputeNote, DisputeRecord

            dispute = (
                DisputeRecord.objects.select_related(
                    "submission",
                    "submission__match",
                    "opened_by_user",
                )
                .filter(pk=request.POST.get("object_id"))
                .first()
            )
            if not dispute or not _can_add_dispute_note(request.user, dispute):
                raise Http404("Dispute not found.")
            DisputeNote.objects.create(
                dispute=dispute,
                author=request.user,
                body=note_body[:2000],
                visibility=visibility,
            )
            messages.success(request, "Dispute note added.")
        except Http404:
            messages.error(request, "Dispute not found.")
        except Exception as exc:
            logger.exception("Failed to add dispute note")
            messages.error(request, str(exc))
        return redirect("dashboard:competitive_dispute_center")

    groups = _competitive_review_groups(request.user, staff_scope=staff_scope)
    total_count = sum(group["count"] for group in groups)
    return render(request, "dashboard/competitive_review.html", {
        "review_groups": groups,
        "total_count": total_count,
        "workspace_title": "Dispute Center",
        "workspace_eyebrow": "Competitive Review",
        "workspace_badge": "Staff Queue" if staff_scope else "Your Items",
        "workspace_description": (
            "Open reviews, disputes, and proof checks connected to your teams and Missions. "
            "Staff see the full queue; participants only see related items."
        ),
        "is_staff_workspace": staff_scope,
        "dispute_center_url": "",
        "hub_url": reverse("dashboard:competitive_hub"),
    })


@staff_member_required
def competitive_review_workspace_view(request: HttpRequest) -> HttpResponse:
    """Staff queue linking to existing service-backed admin controls."""
    groups = _competitive_review_groups(request.user, staff_scope=True)
    total_count = sum(group["count"] for group in groups)
    return render(request, "dashboard/competitive_review.html", {
        "review_groups": groups,
        "total_count": total_count,
        "workspace_title": "Review Workspace",
        "workspace_eyebrow": "Competitive Operations",
        "workspace_badge": "Staff Only",
        "workspace_description": (
            "A lightweight staff queue for competitive items that need operator attention. "
            "Settlement, refunds, verification, and dispute decisions stay in service-backed Django admin actions."
        ),
        "is_staff_workspace": True,
        "dispute_center_url": reverse("dashboard:competitive_dispute_center"),
        "hub_url": reverse("dashboard:competitive_hub"),
    })


@login_required
def competitive_showdown_detail_view(request: HttpRequest, challenge_id) -> HttpResponse:
    from apps.competition.models import Challenge

    showdown = (
        Challenge.objects.select_related("challenger_team", "challenged_team", "game", "match__tournament")
        .prefetch_related("result_submissions__team", "match__result_submissions__disputes__notes")
        .filter(pk=challenge_id)
        .first()
    )
    if not showdown:
        raise Http404("Showdown not found.")
    _require_team_access(request.user, showdown.challenger_team_id, showdown.challenged_team_id)

    team_ids = _active_team_ids_for_user(request.user)
    viewer_team_id = next(
        (team_id for team_id in (showdown.challenger_team_id, showdown.challenged_team_id) if team_id in team_ids),
        None,
    )
    review_state = _match_review_state(showdown.match, viewer_team_id=viewer_team_id)
    match_url = _match_room_url(showdown.match)
    submissions = list(showdown.result_submissions.all())
    if showdown.match:
        submissions.extend(list(showdown.match.result_submissions.all()))

    timeline = [
        _timeline_item("Created", "done", showdown.created_at),
        _timeline_item("Accepted", "done" if showdown.accepted_at else "pending", showdown.accepted_at),
        _timeline_item("Match Room Ready", "done" if match_url else "pending", note="Linked to tournament Match Room." if match_url else "Preparing linked room."),
        _timeline_item(
            "Result Submitted",
            "done" if review_state["submission_count"] or showdown.status in {"PENDING_CONFIRMATION", "COMPLETED", "SETTLED"} else "pending",
            showdown.completed_at,
        ),
        _timeline_item("Under Review", "active" if showdown.status == "DISPUTED" or review_state["state"] == "under_review" else "pending"),
        _timeline_item("Settled", "done" if showdown.settled_at else "pending", showdown.settled_at),
    ]

    return render(request, "dashboard/competitive_detail.html", {
        "detail_type": "Showdown",
        "accent": "cyan",
        "page_title": showdown.title or f"Showdown {showdown.reference_code}",
        "status_label": _status_label(showdown.status),
        "primary_action": {"label": "Enter Match Room", "url": match_url} if match_url else None,
        "review_action": (
            {"label": "Open Dispute Center", "url": reverse("dashboard:competitive_dispute_center")}
            if showdown.status == "DISPUTED" or review_state["state"] == "under_review"
            else None
        ),
        "hub_url": "/dashboard/competitive/#showdown",
        "summary_cards": [
            {"label": "Game", "value": getattr(showdown.game, "display_name", None) or getattr(showdown.game, "name", "")},
            {"label": "Entry Fee", "value": f"{showdown.entry_fee_dc or 0} DC"},
            {"label": "Reward", "value": f"{getattr(showdown, 'prize_pot_dc', 0) or 0} DC"},
            {"label": "Schedule", "value": _format_dt(showdown.scheduled_at) or "Not scheduled"},
        ],
        "participants": [
            {"label": "Issuing Team", "name": getattr(showdown.challenger_team, "name", "Team")},
            {"label": "Opponent Team", "name": getattr(showdown.challenged_team, "name", "Waiting for opponent")},
        ],
        "proof_state": review_state,
        "review_notes": _match_dispute_notes(showdown.match, user=request.user),
        "timeline": timeline,
        "submissions": _submission_cards(submissions),
    })


@login_required
def competitive_bounty_detail_view(request: HttpRequest, bounty_id) -> HttpResponse:
    from apps.competition.models import Bounty

    bounty = (
        Bounty.objects.select_related("issuer_team", "game")
        .prefetch_related("claims__claiming_team", "claims__match__tournament")
        .filter(pk=bounty_id)
        .first()
    )
    if not bounty:
        raise Http404("Bounty not found.")
    _require_team_access(request.user, bounty.issuer_team_id)

    claim_cards = []
    for claim in bounty.claims.all():
        claim_cards.append({
            "team": getattr(claim.claiming_team, "name", "Claiming team"),
            "status": _status_label(claim.status),
            "result": "Bounty claim",
            "score": {},
            "proof_url": claim.evidence_url or "",
            "submitted_at": _format_dt(claim.claimed_at),
            "detail_url": f"/dashboard/competitive/bounty-claims/{claim.id}/",
        })

    return render(request, "dashboard/competitive_detail.html", {
        "detail_type": "Bounty",
        "accent": "neon",
        "page_title": bounty.title,
        "status_label": _status_label(bounty.status),
        "review_action": (
            {"label": "Open Dispute Center", "url": reverse("dashboard:competitive_dispute_center")}
            if any(claim.status == "PENDING" for claim in bounty.claims.all())
            else None
        ),
        "hub_url": "/dashboard/competitive/#bounty",
        "summary_cards": [
            {"label": "Game", "value": getattr(bounty.game, "display_name", None) or getattr(bounty.game, "name", "")},
            {"label": "Reward", "value": f"{bounty.reward_amount_dc or 0} DC"},
            {"label": "Challenger Entry", "value": f"{bounty.challenger_entry_fee_dc or 0} DC"},
            {"label": "Created", "value": _format_dt(bounty.created_at)},
        ],
        "participants": [
            {"label": "Issuer Team", "name": getattr(bounty.issuer_team, "name", "Team")},
        ],
        "proof_state": {
            "label": "Bounty Board",
            "description": "Claims and proof status appear here without exposing private admin notes.",
            "submission_count": len(claim_cards),
            "open_dispute_count": 0,
        },
        "timeline": [
            _timeline_item("Placed", "done", bounty.created_at),
            _timeline_item("Claimed", "done" if bounty.status in {"CLAIMED", "VERIFIED", "PAID"} else "pending"),
            _timeline_item("Review", "active" if bounty.status in {"ACTIVE", "CLAIMED"} else "done"),
            _timeline_item("Settled", "done" if bounty.status in {"VERIFIED", "PAID"} else "pending"),
        ],
        "submissions": claim_cards,
    })


@login_required
def competitive_mission_detail_view(request: HttpRequest, enrollment_id) -> HttpResponse:
    from apps.contracts.models import ContractEnrollment
    from apps.contracts.services import ContractService

    enrollment = (
        ContractEnrollment.objects.select_related("user", "template", "template__game")
        .prefetch_related("proofs")
        .filter(pk=enrollment_id)
        .first()
    )
    if not enrollment:
        raise Http404("Mission not found.")
    if enrollment.user_id != request.user.id and not (request.user.is_staff or request.user.is_superuser):
        raise Http404("Mission not found.")

    if request.method == "POST":
        try:
            ContractService.submit_proof(
                enrollment_id=enrollment.pk,
                user=request.user,
                proof_url=request.POST.get("proof_url", ""),
                notes=request.POST.get("notes", ""),
                proof_file=request.FILES.get("proof_file"),
            )
            messages.success(request, "Mission proof submitted for review.")
        except Exception as exc:
            messages.error(request, str(exc))
        return redirect("dashboard:competitive_mission_detail", enrollment_id=enrollment.pk)

    template = enrollment.template
    now = timezone.now()
    if enrollment.status == "ACTIVE" and enrollment.deadline_at > now:
        remaining = enrollment.deadline_at - now
        hours = max(0, int(remaining.total_seconds() // 3600))
        minutes = max(0, int((remaining.total_seconds() % 3600) // 60))
        time_remaining = f"{hours}h {minutes}m remaining"
    elif enrollment.status == "ACTIVE":
        time_remaining = "Deadline passed"
    else:
        time_remaining = "Closed"

    progress = enrollment.progress if isinstance(enrollment.progress, dict) else {}
    progress_rows = [{"label": _status_label(key), "value": value} for key, value in progress.items()]
    if not progress_rows:
        progress_rows = [{"label": "Progress", "value": "No tracked progress yet"}]
    proofs = list(enrollment.proofs.all())
    latest_proof = proofs[0] if proofs else None
    can_submit_proof = enrollment.status == "ACTIVE" and not any(
        proof.status == "PENDING_REVIEW" for proof in proofs
    )

    review_label = {
        "ACTIVE": "Mission Active",
        "COMPLETED": "Mission Completed",
        "FAILED": "Mission Failed",
        "EXPIRED": "Expired",
        "CANCELLED": "Closed",
        "VOIDED": "Refunded",
    }.get(enrollment.status, "Mission Status")
    if latest_proof:
        review_label = {
            "PENDING_REVIEW": "Proof Under Review",
            "ACCEPTED": "Proof Accepted",
            "REJECTED": "Proof Rejected",
        }.get(latest_proof.status, review_label)
    review_description = {
        "ACTIVE": "Progress is tracked by the Mission verification workflow. Manual review can be handled by operators if needed.",
        "COMPLETED": "The Mission has been completed and reward handling has finished through the Mission service.",
        "FAILED": "The Mission goal was not completed successfully.",
        "EXPIRED": "The Mission deadline passed before completion.",
        "CANCELLED": "This Mission enrollment was closed.",
        "VOIDED": "This Mission enrollment was voided through operator remediation.",
    }.get(enrollment.status, "Mission state is available.")
    if latest_proof:
        review_description = {
            "PENDING_REVIEW": "Your latest Mission proof is waiting for operator review.",
            "ACCEPTED": "Your latest Mission proof was accepted. Mission completion still requires service-backed resolution.",
            "REJECTED": "Your latest Mission proof was rejected. You can submit updated proof while the Mission is active.",
        }.get(latest_proof.status, review_description)

    timeline = [
        _timeline_item("Enrolled", "done", enrollment.enrolled_at),
        _timeline_item("Active / Progress", "active" if enrollment.status == "ACTIVE" else "done"),
        _timeline_item(
            "Proof Submitted",
            "done" if latest_proof else ("pending" if enrollment.status == "ACTIVE" else "done"),
            getattr(latest_proof, "submitted_at", None),
        ),
        _timeline_item(
            "Review",
            "active" if latest_proof and latest_proof.status == "PENDING_REVIEW" else ("done" if latest_proof else "pending"),
            getattr(latest_proof, "reviewed_at", None),
        ),
        _timeline_item(
            "Closed",
            "done" if enrollment.status in {"COMPLETED", "FAILED", "EXPIRED", "CANCELLED", "VOIDED"} else "pending",
            enrollment.resolved_at,
            _status_label(enrollment.closure_reason) if enrollment.closure_reason else "",
        ),
    ]

    return render(request, "dashboard/competitive_detail.html", {
        "detail_type": "Missions",
        "accent": "violet",
        "page_title": template.title,
        "status_label": _status_label(enrollment.status),
        "review_action": (
            {"label": "Open Dispute Center", "url": reverse("dashboard:competitive_dispute_center")}
            if latest_proof and latest_proof.status in {"PENDING_REVIEW", "REJECTED"}
            else None
        ),
        "hub_url": "/dashboard/competitive/#missions",
        "summary_cards": [
            {"label": "Game", "value": getattr(template.game, "display_name", None) or getattr(template.game, "name", "")},
            {"label": "Entry Fee", "value": f"{template.entry_fee_dc or 0} DC"},
            {"label": "Reward", "value": f"{template.reward_dc or 0} DC"},
            {"label": "Deadline", "value": _format_dt(enrollment.deadline_at)},
        ],
        "participants": [
            {"label": "Player", "name": enrollment.user.get_username()},
            {"label": "Reference", "name": enrollment.reference_code},
        ],
        "proof_state": {
            "label": review_label,
            "description": review_description,
            "submission_count": len(proofs),
            "open_dispute_count": 0,
        },
        "timeline": timeline,
        "mission": {
            "description": template.description,
            "goal_type": template.get_goal_type_display(),
            "goal_spec": template.goal_spec if isinstance(template.goal_spec, dict) else {},
            "progress_rows": progress_rows,
            "time_remaining": time_remaining,
            "closure": _status_label(enrollment.closure_reason),
            "closure_note": enrollment.closure_note,
            "can_submit_proof": can_submit_proof,
            "proofs": [
                {
                    "status": _status_label(proof.status),
                    "proof_url": proof.proof_url,
                    "proof_file_url": _mission_proof_file_url(proof),
                    "notes": proof.notes,
                    "submitted_at": _format_dt(proof.submitted_at),
                    "reviewed_at": _format_dt(proof.reviewed_at),
                }
                for proof in proofs[:5]
            ],
        },
        "submissions": [],
    })


@login_required
def competitive_bounty_claim_detail_view(request: HttpRequest, claim_id) -> HttpResponse:
    from apps.competition.models import BountyClaim

    claim = (
        BountyClaim.objects.select_related(
            "bounty",
            "bounty__issuer_team",
            "bounty__game",
            "claiming_team",
            "challenge",
            "challenge__match__tournament",
            "match__tournament",
        )
        .prefetch_related("match__result_submissions__disputes__notes", "challenge__match__result_submissions__disputes__notes")
        .filter(pk=claim_id)
        .first()
    )
    if not claim:
        raise Http404("Bounty claim not found.")
    _require_team_access(request.user, claim.bounty.issuer_team_id, claim.claiming_team_id)

    team_ids = _active_team_ids_for_user(request.user)
    viewer_team_id = claim.claiming_team_id if claim.claiming_team_id in team_ids else claim.bounty.issuer_team_id
    match = claim.match or getattr(claim.challenge, "match", None)
    match_url = _match_room_url(match)
    review_state = _match_review_state(match, viewer_team_id=viewer_team_id)
    submissions = list(match.result_submissions.all()) if match else []
    if claim.evidence_url:
        submissions.append(claim)

    return render(request, "dashboard/competitive_detail.html", {
        "detail_type": "Bounty Claim",
        "accent": "neon",
        "page_title": claim.bounty.title,
        "status_label": _status_label(claim.status),
        "primary_action": {"label": "Enter Match Room", "url": match_url} if match_url else None,
        "review_action": (
            {"label": "Open Dispute Center", "url": reverse("dashboard:competitive_dispute_center")}
            if claim.status == "PENDING" or review_state["state"] == "under_review"
            else None
        ),
        "hub_url": "/dashboard/competitive/#bounty",
        "summary_cards": [
            {"label": "Game", "value": getattr(claim.bounty.game, "display_name", None) or getattr(claim.bounty.game, "name", "")},
            {"label": "Reward", "value": f"{claim.bounty.reward_amount_dc or 0} DC"},
            {"label": "Claimed", "value": _format_dt(claim.claimed_at)},
            {"label": "Verified", "value": _format_dt(claim.verified_at) or "Pending review"},
        ],
        "participants": [
            {"label": "Issuer Team", "name": getattr(claim.bounty.issuer_team, "name", "Team")},
            {"label": "Claiming Team", "name": getattr(claim.claiming_team, "name", "Team")},
        ],
        "proof_state": review_state,
        "review_notes": _match_dispute_notes(match, user=request.user),
        "timeline": [
            _timeline_item("Bounty Placed", "done", claim.bounty.created_at),
            _timeline_item("Claim Submitted", "done", claim.claimed_at),
            _timeline_item("Match Room Ready", "done" if match_url else "pending"),
            _timeline_item("Proof Review", "active" if claim.status == "PENDING" else "done"),
            _timeline_item("Settled", "done" if claim.status in {"VERIFIED", "PAID"} else "pending", claim.verified_at),
        ],
        "submissions": _submission_cards(submissions),
    })


@login_required
def competitive_dropzone_lobby_detail_view(request: HttpRequest, lobby_id) -> HttpResponse:
    from apps.royale.models import RoyaleEntry, RoyaleLobby

    lobby = (
        RoyaleLobby.objects.select_related("game", "tournament")
        .prefetch_related("entries__user")
        .filter(pk=lobby_id)
        .first()
    )
    if not lobby:
        raise Http404("Dropzone lobby not found.")

    user_entry = None
    if request.user.is_authenticated:
        user_entry = next((entry for entry in lobby.entries.all() if entry.user_id == request.user.id), None)
    if not lobby.is_public and not user_entry and not (request.user.is_staff or request.user.is_superuser):
        raise Http404("Dropzone lobby not found.")

    now = timezone.now()
    credential_entry_statuses = {"RESERVED", "CONFIRMED", "SCORED", "NO_SHOW"}
    credentials_visible = bool(
        user_entry
        and user_entry.status in credential_entry_statuses
        and lobby.scheduled_at <= now
        and (lobby.room_id or lobby.room_password)
    )
    if credentials_visible:
        credential_status = "Room credentials are available for your entry."
    elif not (lobby.room_id or lobby.room_password):
        credential_status = "Room credentials have not been published yet."
    else:
        credential_status = f"Room credentials unlock at {_format_dt(lobby.scheduled_at)} for eligible entrants."

    distribution = lobby.prize_distribution if isinstance(lobby.prize_distribution, dict) else {}
    splits = distribution.get("splits") if isinstance(distribution.get("splits"), dict) else {}
    mode = distribution.get("mode") or ""
    suffix = "%" if mode == "PERCENT" else " DC"
    reward_rules = [f"#{place}: {amount}{suffix}" for place, amount in list(splits.items())[:8]]

    entries = list(lobby.entries.all())
    has_scores = any(entry.placement is not None or entry.kills is not None for entry in entries)
    show_results = has_scores or lobby.status in {"SCORING", "SETTLED"}
    result_entries = []
    if show_results:
        for entry in sorted(entries, key=lambda item: (item.placement is None, item.placement or 9999, -(item.kills or 0))):
            result_entries.append({
                "player": entry.user.get_username(),
                "placement": entry.placement,
                "kills": entry.kills,
                "status": _status_label(entry.status),
                "is_current_user": entry.user_id == request.user.id,
            })

    user_entry_url = f"/dashboard/competitive/dropzone/entries/{user_entry.id}/" if user_entry else ""

    return render(request, "dashboard/competitive_detail.html", {
        "detail_type": "Dropzone Lobby",
        "accent": "gold",
        "page_title": lobby.title,
        "status_label": _status_label(lobby.status),
        "review_action": (
            {"label": "Open Dispute Center", "url": reverse("dashboard:competitive_dispute_center")}
            if lobby.status == "SCORING"
            else None
        ),
        "hub_url": "/dashboard/competitive/#dropzone",
        "summary_cards": [
            {"label": "Game", "value": getattr(lobby.game, "display_name", None) or getattr(lobby.game, "name", "")},
            {"label": "Schedule", "value": _format_dt(lobby.scheduled_at)},
            {"label": "Capacity", "value": f"{lobby.reserved_count}/{lobby.slot_capacity} reserved"},
            {"label": "Entry Fee", "value": f"{lobby.entry_fee_dc or 0} DC"},
        ],
        "participants": [
            {"label": "Lobby", "name": lobby.reference_code},
            {"label": "Your Entry", "name": _status_label(user_entry.status) if user_entry else "No entry reserved"},
        ],
        "proof_state": {
            "label": "Scoring Complete" if lobby.status == "SETTLED" else ("Scoring In Progress" if show_results else "Lobby Scheduled"),
            "description": "Dropzone scoring is operator-recorded from placement and kills. Private operator notes are not shown.",
            "submission_count": len(result_entries),
            "open_dispute_count": 0,
        },
        "timeline": [
            _timeline_item("Announced", "done", lobby.created_at),
            _timeline_item("Reservations", "active" if lobby.status in {"ANNOUNCED", "FILLING", "FULL"} else "done"),
            _timeline_item("Room Reveal", "done" if credentials_visible or lobby.scheduled_at <= now else "pending", lobby.scheduled_at, credential_status),
            _timeline_item("Live / Scoring", "active" if lobby.status in {"LIVE", "SCORING"} else ("done" if lobby.status == "SETTLED" else "pending")),
            _timeline_item("Settled", "done" if lobby.status == "SETTLED" else "pending"),
        ],
        "dropzone_lobby": {
            "credential_status": credential_status,
            "credentials_visible": credentials_visible,
            "room_id": lobby.room_id if credentials_visible else "",
            "room_password": lobby.room_password if credentials_visible else "",
            "reward_rules": reward_rules,
            "user_entry_url": user_entry_url,
            "user_entry_status": _status_label(user_entry.status) if user_entry else "",
            "show_results": show_results,
            "result_entries": result_entries,
        },
        "submissions": [],
    })


@login_required
def competitive_dropzone_entry_detail_view(request: HttpRequest, entry_id) -> HttpResponse:
    from apps.royale.models import RoyaleEntry

    entry = (
        RoyaleEntry.objects.select_related("lobby", "lobby__game", "lobby__tournament", "user")
        .filter(pk=entry_id)
        .first()
    )
    if not entry:
        raise Http404("Dropzone entry not found.")
    if entry.user_id != request.user.id and not (request.user.is_staff or request.user.is_superuser):
        raise Http404("Dropzone entry not found.")

    lobby = entry.lobby
    now = timezone.now()
    credentials_visible = bool(
        entry.user_id == request.user.id
        and entry.status in {"RESERVED", "CONFIRMED", "SCORED", "NO_SHOW"}
        and lobby.scheduled_at <= now
        and (lobby.room_id or lobby.room_password)
    )
    credential_status = (
        "Room credentials are available."
        if credentials_visible
        else f"Room credentials unlock at {_format_dt(lobby.scheduled_at)}."
    )
    if not (lobby.room_id or lobby.room_password):
        credential_status = "Room credentials have not been published yet."

    timeline = [
        _timeline_item("Reserved", "done", entry.reserved_at),
        _timeline_item("Room Reveal", "done" if credentials_visible else "pending", lobby.scheduled_at, credential_status),
        _timeline_item("Live / Scoring", "active" if lobby.status in {"LIVE", "SCORING"} else ("done" if lobby.status == "SETTLED" else "pending")),
        _timeline_item("Settled", "done" if lobby.status == "SETTLED" or entry.resolved_at else "pending", entry.resolved_at),
    ]

    rules_summary = []
    distribution = lobby.prize_distribution or {}
    splits = distribution.get("splits") if isinstance(distribution, dict) else {}
    mode = distribution.get("mode") if isinstance(distribution, dict) else ""
    if splits:
        suffix = "%" if mode == "PERCENT" else " DC"
        rules_summary = [f"#{place}: {amount}{suffix}" for place, amount in list(splits.items())[:6]]

    return render(request, "dashboard/competitive_detail.html", {
        "detail_type": "Dropzone",
        "accent": "gold",
        "page_title": lobby.title,
        "status_label": _status_label(entry.status),
        "review_action": (
            {"label": "Open Dispute Center", "url": reverse("dashboard:competitive_dispute_center")}
            if lobby.status == "SCORING"
            else None
        ),
        "hub_url": "/dashboard/competitive/#dropzone",
        "summary_cards": [
            {"label": "Game", "value": getattr(lobby.game, "display_name", None) or getattr(lobby.game, "name", "")},
            {"label": "Schedule", "value": _format_dt(lobby.scheduled_at)},
            {"label": "Slots", "value": f"{lobby.reserved_count}/{lobby.slot_capacity} reserved"},
            {"label": "Entry Fee", "value": f"{lobby.entry_fee_dc or 0} DC"},
        ],
        "participants": [
            {"label": "Entry", "name": request.user.get_username()},
            {"label": "Lobby", "name": lobby.reference_code},
        ],
        "proof_state": {
            "label": "Dropzone Entry",
            "description": "Placement and kill scoring are recorded by operators after the lobby is played.",
            "submission_count": 1 if entry.placement is not None else 0,
            "open_dispute_count": 0,
        },
        "timeline": timeline,
        "dropzone": {
            "placement": entry.placement,
            "kills": entry.kills,
            "entry_status": _status_label(entry.status),
            "lobby_status": _status_label(lobby.status),
            "closure": _status_label(entry.closure_reason or lobby.closure_reason),
            "credential_status": credential_status,
            "credentials_visible": credentials_visible,
            "room_id": lobby.room_id if credentials_visible else "",
            "room_password": lobby.room_password if credentials_visible else "",
            "rules_summary": rules_summary,
        },
        "submissions": [],
    })


def _xp_level_data(xp: int, level: int) -> dict:
    """
    Compute XP progress fields for the XP/Level widget.
    Formula: each level requires 500 XP (linear curve).
    Level 1 = 0–499 XP, Level 2 = 500–999 XP, etc.
    """
    xp = max(0, int(xp or 0))
    xp_per_level = 500
    computed_level = max(1, xp // xp_per_level + 1)
    # Trust profile.level if set; fall back to computed
    display_level = max(level or 1, computed_level)
    xp_floor = (display_level - 1) * xp_per_level      # XP at start of current level
    xp_in_level = max(0, xp - xp_floor)
    xp_to_next = max(0, xp_per_level - xp_in_level)
    xp_pct = min(100, int(xp_in_level / xp_per_level * 100))
    return {
        "xp_total": xp,
        "xp_in_level": xp_in_level,
        "xp_needed": xp_per_level,
        "xp_to_next": xp_to_next,
        "xp_pct": xp_pct,
        "next_level": display_level + 1,
    }


def _up_next(next_match, imminent):
    """The one match the Dashboard leads with: the nearest one, with the room state of the imminent lobby if it is the same match."""
    nm = next_match or imminent
    if not nm or not nm.get("match_id"):
        return None
    lobby = imminent if imminent and imminent.get("match_id") == nm["match_id"] else nm
    state = nm.get("state") or nm.get("match_state") or ""
    room_open = state in ("live", "check_in", "ready") or bool(lobby.get("lobby_open"))
    when = nm.get("scheduled_time")
    overdue = state == "scheduled" and when and when < timezone.now() - timedelta(hours=2)
    hint = ("This match is past its time. Open the Hub to reschedule." if overdue else
            "Your match is live. Jump in." if state == "live" else
            "Check-in is open. Confirm you are ready." if state == "check_in" else
            "The room is open." if room_open else "The room opens close to kick-off.")
    slug = nm.get("tournament_slug", "")
    return {
        "can_check_in": state == "check_in",
        "check_in_url": "/tournaments/%s/matches/%s/room/check-in/" % (slug, nm["match_id"]),
        "tournament_name": nm.get("tournament_name", ""),
        "opponent_name": nm.get("opponent_name", ""),
        "scheduled_time": nm.get("scheduled_time"),
        "is_live": state == "live",
        "overdue": bool(overdue),
        "hint": hint,
        "room_open": room_open,
        "room_url": nm.get("match_room_url", ""),
        "hub_url": "/tournaments/%s/hub/" % slug,
        "game_icon": nm.get("game_icon") or "",
    }


@login_required
@require_POST
def pin_team(request: HttpRequest) -> JsonResponse:
    """Pin one of your squads so it leads the Dashboard. Only teams you are an active member of can be pinned."""
    from apps.organizations.choices import MembershipStatus
    from apps.organizations.models.membership import TeamMembership

    try:
        team_id = int(request.POST.get("team_id", ""))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False}, status=400)
    if not TeamMembership.objects.filter(user=request.user, team_id=team_id, status=MembershipStatus.ACTIVE).exists():
        return JsonResponse({"ok": False}, status=403)
    profile = getattr(request.user, "profile", None)
    if profile is None:
        return JsonResponse({"ok": False}, status=404)
    profile.primary_team_id = team_id
    profile.save(update_fields=["primary_team"])
    return JsonResponse({"ok": True})


@login_required
def dashboard_index(request: HttpRequest) -> HttpResponse:
    """
    Comprehensive Dashboard — the user's command center.

    Pulls data from every major subsystem with graceful degradation:
    teams, invites, tournaments, matches, leaderboards, economy,
    notifications, profile, achievements.
    """
    from apps.organizations.models import Team
    from apps.organizations.models.membership import TeamMembership
    from apps.organizations.models.team_invite import TeamInvite
    from apps.organizations.choices import MembershipStatus
    from apps.notifications.models import Notification

    user = request.user
    # ?week=N offsets the week schedule by N weeks (not the whole view)
    week_offset = 0
    try:
        week_offset = int(request.GET.get("week", 0))
        week_offset = max(-4, min(4, week_offset))
    except (TypeError, ValueError):
        pass
    now = timezone.now()  # always real time; week_offset passed separately to schedule
    game_map = _build_game_lookup()

    # Detailed game lookup — includes slug and short_code for GameProfile queries
    game_detail_map = {}
    try:
        Game = _safe_model("games.Game")
        if Game:
            for g in Game.objects.all().only("id", "name", "slug", "icon", "logo", "primary_color", "short_code"):
                game_detail_map[g.id] = {
                    "name": g.name,
                    "slug": getattr(g, "slug", "") or "",
                    "icon": _img_url(g, "icon"),
                    "logo": _img_url(g, "logo"),
                    "color": getattr(g, "primary_color", "#6366F1") or "#6366F1",
                    "code": getattr(g, "short_code", "") or "",
                }
    except Exception:
        pass

    # ── 1. USER PROFILE ─────────────────────────────────────────────────
    profile = None
    profile_data = {}
    try:
        Profile = _safe_model("user_profile.UserProfile")
        if Profile:
            profile_qs = Profile.objects.filter(user=user)
            try:
                profile_qs = profile_qs.select_related("primary_team", "primary_game")
            except Exception:
                pass
            profile = profile_qs.first()
        if profile:
            avatar = _img_url(profile, "avatar")
            banner = _img_url(profile, "banner")
            profile_data = {
                "display_name": getattr(profile, "display_name", "") or user.get_full_name() or user.username,
                "avatar_url": avatar,
                "banner_url": banner,
                "slug": getattr(profile, "slug", user.username),
                "lft_status": getattr(profile, "lft_status", None) or getattr(profile, "LFTStatus", None),
                "kyc_status": getattr(profile, "kyc_status", ""),
                "reputation_score": getattr(profile, "reputation_score", 100),
                "level": getattr(profile, "level", 1),
                "xp": getattr(profile, "xp", 0),
                **_xp_level_data(
                    getattr(profile, "xp", 0),
                    getattr(profile, "level", 1),
                ),
            }
        else:
            profile_data = {
                "display_name": user.get_full_name() or user.username,
                "avatar_url": None,
                "slug": user.username,
                "lft_status": None,
                "kyc_status": "",
            }
    except Exception:
        profile_data = {
            "display_name": user.get_full_name() or user.username,
            "avatar_url": None,
            "slug": user.username,
            "lft_status": None,
            "kyc_status": "",
        }

    primary_team_id = getattr(profile, "primary_team_id", None) if profile else None
    primary_game_id = getattr(profile, "primary_game_id", None) if profile else None
    if not primary_game_id and profile:
        try:
            primary_game_id = getattr(getattr(profile, "primary_team", None), "game_id", None)
        except Exception:
            primary_game_id = None

    # ── 2. MY TEAMS ─────────────────────────────────────────────────────
    my_teams = []
    try:
        memberships_qs = (
            TeamMembership.objects.filter(user=user, status=MembershipStatus.ACTIVE)
            .select_related("team", "team__organization")
        )
        if primary_team_id:
            primary_order = models.Case(
                models.When(team_id=primary_team_id, then=models.Value(0)),
                default=models.Value(1),
                output_field=models.IntegerField(),
            )
            memberships_qs = memberships_qs.order_by(primary_order, "-joined_at")
        elif primary_game_id:
            primary_order = models.Case(
                models.When(team__game_id=primary_game_id, then=models.Value(0)),
                default=models.Value(1),
                output_field=models.IntegerField(),
            )
            memberships_qs = memberships_qs.order_by(primary_order, "-joined_at")
        else:
            memberships_qs = memberships_qs.order_by("-joined_at")
        memberships = memberships_qs[:8]
        for m in memberships:
            t = m.team
            member_ct = _safe_int(
                lambda: TeamMembership.objects.filter(team=t, status=MembershipStatus.ACTIVE).count()
            )
            # Pending join request count for admins/owners
            jr_count = 0
            if m.role in ('OWNER', 'MANAGER'):
                try:
                    from apps.organizations.models.join_request import TeamJoinRequest
                    jr_count = TeamJoinRequest.objects.filter(
                        team=t,
                        status__in=['PENDING', 'TRYOUT_SCHEDULED', 'TRYOUT_COMPLETED', 'OFFER_SENT'],
                    ).count()
                except Exception:
                    pass
            # Organization association
            org_obj = getattr(t, 'organization', None)
            team_org = None
            if org_obj:
                team_org = {
                    "name": org_obj.name,
                    "slug": getattr(org_obj, "slug", ""),
                    "logo": _img_url(org_obj),
                    "verified": getattr(org_obj, "is_verified", False),
                }
            gd = game_detail_map.get(t.game_id, {})
            is_tc = bool(getattr(m, "is_tournament_captain", False))
            is_primary_team = bool(primary_team_id and t.id == primary_team_id)
            is_primary_game = bool(primary_game_id and t.game_id == primary_game_id)
            my_teams.append({
                "id": t.id, "name": t.name, "slug": t.slug,
                "logo_url": _img_url(t),
                "role": m.role,
                "is_tournament_captain": is_tc,
                "is_primary": is_primary_team or (not primary_team_id and is_primary_game),
                "is_primary_game": is_primary_game,
                "game_id": t.game_id,
                "game_name": game_map.get(t.game_id, ""),
                "game_slug": gd.get("slug", ""),
                "game_icon": gd.get("icon", ""),
                "game_color": gd.get("color", "#6366F1"),
                "game_code": gd.get("code", ""),
                "member_count": member_ct,
                "tag": getattr(t, "tag", "") or "",
                "status": getattr(t, "status", ""),
                "pending_jr_count": jr_count,
                "org": team_org,
            })
    except Exception:
        logger.debug("Dashboard: teams query failed", exc_info=True)

    # Batch-fetch roster data for team cards
    try:
        if my_teams:
            team_id_list = [t["id"] for t in my_teams]
            roster_qs = (
                TeamMembership.objects.filter(
                    team_id__in=team_id_list,
                    status=MembershipStatus.ACTIVE,
                )
                .select_related("user")
                .order_by("team_id", "joined_at")
            )

            # Batch-load user avatars
            member_user_ids = [rm.user_id for rm in roster_qs]
            Profile = _safe_model("user_profile.UserProfile")
            avatar_map = {}
            if Profile and member_user_ids:
                for p in Profile.objects.filter(user_id__in=member_user_ids).only("user_id", "avatar"):
                    avatar_map[p.user_id] = _img_url(p, "avatar")

            roster_data = {}
            for rm in roster_qs:
                lst = roster_data.setdefault(rm.team_id, [])
                if len(lst) < 5:
                    uname = rm.user.username
                    initials = ''.join([w[0] for w in uname.split()[:2]]).upper() or 'U'
                    avatar = avatar_map.get(rm.user_id) or (
                        'https://ui-avatars.com/api/?name=%s&background=222&color=fff&size=64' % initials
                    )
                    lst.append({
                        "name": "You" if rm.user_id == user.id else uname,
                        "isCaptain": rm.role in ("OWNER", "CAPTAIN"),
                        "avatar": avatar,
                        "role": rm.role,
                    })
            for t in my_teams:
                t["roster"] = roster_data.get(t["id"], [])
    except Exception:
        logger.debug("Dashboard: roster query failed", exc_info=True)

    # ── 3. PENDING INVITES ──────────────────────────────────────────────
    pending_invites = []
    try:
        invites = (
            TeamInvite.objects.filter(
                invited_user=user, status="PENDING", expires_at__gt=now,
            )
            .select_related("team", "inviter")
            .order_by("-created_at")[:5]
        )
        for inv in invites:
            pending_invites.append({
                "id": inv.id,
                "team_name": inv.team.name,
                "team_slug": inv.team.slug,
                "team_logo": _img_url(inv.team),
                "role": inv.role,
                "inviter": inv.inviter.username if inv.inviter else "Unknown",
                "created_at": inv.created_at,
                "expires_at": inv.expires_at,
            })
    except Exception:
        logger.debug("Dashboard: invites query failed", exc_info=True)

    # ── 4. RECENT MATCHES (competition.MatchReport) ─────────────────────
    recent_matches = []
    try:
        MatchReport = _safe_model("competition.MatchReport")
        if MatchReport:
            team_ids = [t["id"] for t in my_teams]
            if team_ids:
                reports = (
                    MatchReport.objects.filter(
                        Q(team1_id__in=team_ids) | Q(team2_id__in=team_ids)
                    )
                    .select_related("team1", "team2")
                    .order_by("-created_at")[:6]
                )
                for r in reports:
                    t1_name = getattr(r.team1, "name", "TBD") if r.team1 else "TBD"
                    t2_name = getattr(r.team2, "name", "TBD") if r.team2 else "TBD"
                    recent_matches.append({
                        "id": r.id,
                        "team1_name": t1_name,
                        "team2_name": t2_name,
                        "result": getattr(r, "result", ""),
                        "match_type": getattr(r, "match_type", ""),
                        "game_name": game_map.get(getattr(r, "game_id", None), ""),
                        "game_icon": game_detail_map.get(getattr(r, "game_id", None), {}).get("icon", ""),
                        "created_at": r.created_at,
                        "score_team1": getattr(r, "score_team1", None),
                        "score_team2": getattr(r, "score_team2", None),
                    })
    except Exception:
        logger.debug("Dashboard: matches query failed", exc_info=True)

    # ── 5. MATCH STATS (W / L / D) ──────────────────────────────────────
    match_stats = {"wins": 0, "losses": 0, "draws": 0, "total": 0, "win_rate": 0}
    try:
        MatchReport = _safe_model("competition.MatchReport")
        if MatchReport and my_teams:
            team_ids = [t["id"] for t in my_teams]
            all_reports = MatchReport.objects.filter(
                Q(team1_id__in=team_ids) | Q(team2_id__in=team_ids)
            )
            for r in all_reports:
                result = str(getattr(r, "result", "")).upper()
                is_team1 = r.team1_id in team_ids
                if result == "WIN":
                    if is_team1:
                        match_stats["wins"] += 1
                    else:
                        match_stats["losses"] += 1
                elif result == "LOSS":
                    if is_team1:
                        match_stats["losses"] += 1
                    else:
                        match_stats["wins"] += 1
                elif result == "DRAW":
                    match_stats["draws"] += 1
                match_stats["total"] += 1
            if match_stats["total"] > 0:
                match_stats["win_rate"] = round(
                    match_stats["wins"] / match_stats["total"] * 100
                )
    except Exception:
        logger.debug("Dashboard: match stats query failed", exc_info=True)

    # ── 6. TOURNAMENTS ───────────────────────────────────────────────────
    active_tournaments = []
    tournament_count = 0
    next_match_info = None  # User's upcoming match with room link
    imminent_lobby_alert = None
    try:
        Registration = _safe_model("tournaments.Registration")
        Tournament = _safe_model("tournaments.Tournament")
        Match = _safe_model("tournaments.Match")
        TournamentStaffAssignment = _safe_model("tournaments.TournamentStaffAssignment")
        if Registration and Tournament:
            excluded_statuses = ["cancelled", "rejected", "draft"]
            reg_filter = Q(is_deleted=False)
            reg_filter &= ~Q(status__in=excluded_statuses)
            reg_filter &= Q(user=user) | Q(partner=user) | Q(team_id__in=[t["id"] for t in my_teams])

            regs = list(
                Registration.objects.filter(reg_filter)
                .select_related("tournament", "tournament__game")
                .order_by("-created_at")[:8]
            )
            tournament_ids = [r.tournament_id for r in regs if getattr(r, "tournament_id", None)]
            vnext_staff_tournament_ids = set()

            if tournament_ids and TournamentStaffAssignment:
                try:
                    vnext_staff_tournament_ids = set(
                        TournamentStaffAssignment.objects.filter(
                            user=user,
                            is_active=True,
                            tournament_id__in=tournament_ids,
                        ).values_list("tournament_id", flat=True)
                    )
                except Exception:
                    vnext_staff_tournament_ids = set()

            _completed_statuses = {"completed", "complete", "finished", "ended", "done", "archived"}
            for reg in regs:
                t = reg.tournament
                if t:
                    can_manage = bool(
                        user.is_staff
                        or getattr(t, "organizer_id", None) == user.id
                        or t.id in vnext_staff_tournament_ids
                    )
                    _eff = t.get_effective_status() if hasattr(t, 'get_effective_status') else getattr(t, "status", "")
                    # Skip completed tournaments — only show active/upcoming/live
                    if str(_eff).lower() in _completed_statuses:
                        continue
                    _cur_stage = t.get_current_stage() if hasattr(t, 'get_current_stage') else ''
                    active_tournaments.append({
                        "id": t.id,
                        "name": t.name,
                        "slug": getattr(t, "slug", ""),
                        "status": _eff,
                        "current_stage": _cur_stage or '',
                        "game_name": t.game.display_name if t.game else game_map.get(getattr(t, "game_id", None), ""),
                        "game_icon": _img_url(t.game, "icon") if t.game else None,
                        "banner_url": _img_url(t, "banner_image"),
                        "thumbnail_url": _img_url(t, "thumbnail_image"),
                        "scheduled_at": getattr(t, "scheduled_at", None),
                        "tournament_start": getattr(t, "tournament_start", None),
                        "prize_pool": getattr(t, "prize_pool", None),
                        "format": getattr(t, "format", ""),
                        "reg_status": getattr(reg, "status", ""),
                        "is_live": _eff == "live",
                        "platform": getattr(t, "platform", ""),
                        "max_participants": getattr(t, "max_participants", 0),
                        "can_manage": can_manage,
                    })
            tournament_count = (
                Registration.objects.filter(reg_filter)
                .values("tournament").distinct().count()
            )

        # Find user's next upcoming match across all tournaments
        if Match:
            upcoming_states = ["scheduled", "check_in", "ready", "live"]
            user_team_ids = [t["id"] for t in my_teams]
            q_participant = Q(participant1_id=user.id) | Q(participant2_id=user.id)
            if user_team_ids:
                q_participant |= Q(participant1_id__in=user_team_ids) | Q(participant2_id__in=user_team_ids)
            # Participant IDs may store Registration.id — include those too
            try:
                user_reg_ids = list(
                    Registration.objects.filter(
                        user=user, is_deleted=False,
                    ).values_list("id", flat=True)
                )
                if user_reg_ids:
                    q_participant |= Q(participant1_id__in=user_reg_ids) | Q(participant2_id__in=user_reg_ids)
            except Exception:
                user_reg_ids = []
            # A match well past its time that never started is stale: a real upcoming one outranks it.
            stale = Case(When(state="scheduled", scheduled_time__lt=now - timedelta(hours=2), then=1), default=0, output_field=models.IntegerField())
            nm = (
                Match.objects.filter(q_participant, state__in=upcoming_states, is_deleted=False)
                .select_related("tournament")
                .annotate(_stale=stale)
                .order_by("_stale", "scheduled_time", "round_number", "match_number")
                .first()
            )
            if nm:
                from apps.tournaments.services.match_lobby_service import resolve_lobby_state
                nm_lobby = resolve_lobby_state(nm, now=now)
                nm_lobby_info = nm.lobby_info if isinstance(nm.lobby_info, dict) else {}
                nm_lobby_code = (nm_lobby_info.get('lobby_code') or nm_lobby_info.get('code') or '').strip()
                all_participant_ids = set([user.id] + user_team_ids + user_reg_ids)
                next_match_info = {
                    "match_id": nm.id,
                    "tournament_name": nm.tournament.name if nm.tournament else "",
                    "tournament_slug": nm.tournament.slug if nm.tournament else "",
                    "opponent_name": nm.participant2_name if nm.participant1_id in all_participant_ids else nm.participant1_name,
                    "scheduled_time": nm.scheduled_time,
                    "state": nm.state,
                    "is_live": nm.state == "live",
                    "match_room_url": '/tournaments/%s/matches/%s/room/' % (nm.tournament.slug, nm.id) if nm.tournament else '',
                    "lobby_code": nm_lobby_code,
                    "lobby_status": nm_lobby['state'],
                    "lobby_open": nm_lobby['is_open'],
                    "lobby_state": nm_lobby['state'],
                    "game_icon": _img_url(nm.tournament.game, "icon") if nm.tournament and nm.tournament.game else None,
                }

            window_start = now - timedelta(minutes=5)
            window_end = now + timedelta(minutes=60)
            window_matches = (
                Match.objects.filter(
                    q_participant,
                    state__in=["scheduled", "check_in", "ready", "live"],
                    is_deleted=False,
                    scheduled_time__gte=window_start,
                    scheduled_time__lte=window_end,
                )
                .select_related("tournament", "tournament__game")
                .order_by("scheduled_time", "round_number", "match_number")[:8]
            )
            for wm in window_matches:
                from apps.tournaments.services.match_lobby_service import resolve_lobby_state
                wm_lobby = resolve_lobby_state(wm, now=now)
                lobby_info = wm.lobby_info if isinstance(wm.lobby_info, dict) else {}
                lobby_code = (lobby_info.get('lobby_code') or lobby_info.get('code') or '').strip()

                starts_in_minutes = max(int((wm.scheduled_time - now).total_seconds() // 60), 0)

                all_participant_ids = set([user.id] + user_team_ids + user_reg_ids)
                imminent_lobby_alert = {
                    "match_id": wm.id,
                    "tournament_name": wm.tournament.name if wm.tournament else "",
                    "tournament_slug": wm.tournament.slug if wm.tournament else "",
                    "opponent_name": wm.participant2_name if wm.participant1_id in all_participant_ids else wm.participant1_name,
                    "scheduled_time": wm.scheduled_time,
                    "starts_in_minutes": starts_in_minutes,
                    "lobby_code": lobby_code,
                    "lobby_status": wm_lobby['state'],
                    "lobby_open": wm_lobby['is_open'],
                    "lobby_state": wm_lobby['state'],
                    "match_room_url": '/tournaments/%s/matches/%s/room/' % (wm.tournament.slug, wm.id) if wm.tournament else '',
                    "game_icon": _img_url(wm.tournament.game, "icon") if wm.tournament and wm.tournament.game else None,
                    "match_state": wm.state,
                }
                break
    except Exception:
        logger.debug("Dashboard: tournaments query failed", exc_info=True)

    # ── 7. LEADERBOARD POSITION ──────────────────────────────────────────
    leaderboard_data = []
    try:
        LeaderboardEntry = _safe_model("leaderboards.LeaderboardEntry")
        if LeaderboardEntry:
            entries = (
                LeaderboardEntry.objects.filter(player=user)
                .order_by("rank")[:3]
            )
            for e in entries:
                leaderboard_data.append({
                    "rank": e.rank,
                    "points": getattr(e, "points", 0),
                    "leaderboard_type": getattr(e, "leaderboard_type", ""),
                    "game_name": game_map.get(getattr(e, "game_id", None), ""),
                    "wins": getattr(e, "wins", 0),
                    "losses": getattr(e, "losses", 0),
                    "win_rate": getattr(e, "win_rate", 0),
                })
    except Exception:
        logger.debug("Dashboard: leaderboard query failed", exc_info=True)

    # ── PLATFORM-WIDE ACTIVE TOURNAMENT COUNT ───────────────────────────
    platform_tournament_count = 0
    try:
        Tournament = _safe_model("tournaments.Tournament")
        if Tournament:
            platform_tournament_count = Tournament.objects.exclude(
                status__in=["draft", "cancelled", "completed", "finished", "ended"]
            ).count()
    except Exception:
        pass

    # ── SECTIONS 8–23: Secondary data (wallet, badges, social, etc.) ────
    from .secondary_data import load_secondary_data
    secondary = load_secondary_data(
        user,
        profile=profile,
        my_teams=my_teams,
        game_detail_map=game_detail_map,
        now=now,
        week_offset=week_offset,
    )

    # ── PERFORMANCE LENSES ───────────────────────────────────────────────
    game_passports_list = secondary.get("game_passports", [])
    lenses = []
    primary_lens = None
    try:
        from .lens_builder import build_lenses
        lenses = build_lenses(
            user,
            my_teams,
            game_detail_map,
            game_passports=game_passports_list,
            primary_team_id=primary_team_id,
            primary_game_id=primary_game_id,
        )
        primary_lens = next((lens for lens in lenses if lens.get("is_primary")), None)
        if lenses and not primary_lens:
            lenses[0]["is_primary"] = True
            primary_lens = lenses[0]
    except Exception:
        logger.debug("Dashboard: lens builder failed", exc_info=True)

    # ── IS_NEW_PLAYER detection ──────────────────────────────────────────

    has_passport = bool(game_passports_list)
    has_teams = bool(my_teams)
    has_matches = bool(recent_matches) or match_stats.get("total", 0) > 0
    email_verified = bool(user.is_verified or user.email_verified_at)
    is_new_player = not has_teams and not has_matches and not has_passport and not tournament_count
    passport_settings_url = reverse("user_profile:profile_settings_section", kwargs={"section": "game-passports"})

    # Organizations the user runs (staff role) or plays under (via a squad), for the side rail.
    my_orgs = []
    try:
        from apps.organizations.models import Organization, OrganizationMembership
        seen = {}
        for o in Organization.objects.filter(ceo=user):
            seen[o.pk] = {"name": o.name, "slug": o.slug, "logo": _img_url(o), "verified": getattr(o, "is_verified", False),
                          "role": "CEO", "staff": True, "teams": 0}
        for om in OrganizationMembership.objects.filter(user=user).select_related("organization"):
            o = om.organization
            if o.pk in seen:
                continue
            seen[o.pk] = {"name": o.name, "slug": o.slug, "logo": _img_url(o), "verified": getattr(o, "is_verified", False),
                          "role": om.role, "staff": True, "teams": 0}
        for t in my_teams:
            o = t.get("org")
            if o and o.get("slug"):
                key = next((k for k, v in seen.items() if v["slug"] == o["slug"]), o["slug"])
                row = seen.setdefault(key, {**o, "role": "", "staff": False, "teams": 0})
                row["teams"] += 1
        my_orgs = list(seen.values())[:4]
    except Exception:
        logger.debug("Dashboard: organizations query failed", exc_info=True)

    # ── ONBOARDING STEPS ─────────────────────────────────────────────────
    onboarding_steps = [
        {"key": "account",    "label": "Create your account",        "desc": "Username & display name set",                    "done": True,            "url": None},
        {"key": "email", "label": "Verify your email", "desc": "Secure your account", "done": email_verified, "url": reverse("account:verify_email_otp")},
        {"key": "passport", "label": "Build your Game Passport", "desc": "Add your in-game name and rank", "done": has_passport, "url": passport_settings_url},
        {"key": "team", "label": "Find a team", "desc": "Compete with a roster", "done": has_teams, "url": reverse("organizations:team_find")},
        {"key": "tournament", "label": "Enter your first tournament", "desc": "Browse events and register", "done": bool(tournament_count), "url": reverse("tournaments:list")},
    ]
    onboarding_pct = round(sum(1 for s in onboarding_steps if s["done"]) / len(onboarding_steps) * 100)
    onboarding_done_count = sum(1 for s in onboarding_steps if s["done"])

    # ── ASSEMBLE CONTEXT ─────────────────────────────────────────────────
    context = {
        # Profile
        "profile": profile_data,
        # Teams
        "my_teams": my_teams,
        "team_count": len(my_teams),
        "my_orgs": my_orgs,
        # Invites
        "pending_invites": pending_invites,
        "invite_count": len(pending_invites),
        # Matches
        "recent_matches": recent_matches,
        "match_stats": match_stats,
        # Tournaments
        "active_tournaments": active_tournaments,
        "tournament_count": tournament_count,
        "platform_tournament_count": platform_tournament_count,
        "next_match_info": next_match_info,
        "imminent_lobby_alert": imminent_lobby_alert,
        # Leaderboard
        "leaderboard_data": leaderboard_data,
        # Games map (for template use)
        "games": list(game_map.values()),
        # Week navigation
        "week_offset": week_offset,
        # New Command Center context
        "is_new_player": is_new_player,
        "primary_lens": primary_lens or {},
        "primary_team": next((team for team in my_teams if team.get("is_primary")), my_teams[0] if my_teams else None),
        "primary_team_id": primary_team_id,
        "primary_game_id": primary_game_id,
        "onboarding_steps": onboarding_steps,
        "passport_settings_url": passport_settings_url,
        "onboarding_pct": onboarding_pct,
        "onboarding_done_count": onboarding_done_count,
    }
    # Merge secondary data (wallet, badges, notifications, social, etc.)
    context.update(secondary)

    # Solo players have no team reports: fall back to their tournament results for the win rate.
    if not context["match_stats"].get("total") and (context.get("tm_stats") or {}).get("total"):
        context["match_stats"] = context["tm_stats"]
    my_teams.sort(key=lambda t: not t.get("is_primary"))   # the pinned team leads (stable, so the rest keep their order)
    context["up_next"] = _up_next(next_match_info, imminent_lobby_alert)
    hour = timezone.localtime(now).hour
    context["greeting"] = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    context["match_today"] = bool(
        context["up_next"] and context["up_next"]["scheduled_time"]
        and timezone.localtime(context["up_next"]["scheduled_time"]).date() == timezone.localdate(now)
    )
    # A reschedule proposal waiting for an answer is the most time-sensitive thing after the match itself.
    context["proposal"] = next(
        (n for n in context.get("recent_notifications", []) if not n["is_read"] and "time was proposed" in (n.get("title") or "").lower()),
        None,
    )
    team_requests = sum(int(t.get("pending_jr_count") or 0) for t in my_teams)
    context["team_request_count"] = team_requests
    context["has_team_requests"] = team_requests > 0
    # Follow requests live on the dashboard (moved out of settings): one count query.
    from apps.user_profile.models_main import FollowRequest
    context["follow_request_count"] = FollowRequest.objects.filter(
        target__user=request.user, status=FollowRequest.STATUS_PENDING
    ).count()

    return render(request, "dashboard/index.html", context)
