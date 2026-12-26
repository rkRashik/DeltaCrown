"""What each OwnLobby Control section shows and which actions it offers.

Actions call the same services the TOC and the Django admin already use, so the
rules (who may do what, notifications, payment sync) stay in one place.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from datetime import timedelta

from django.apps import apps
from django.urls import NoReverseMatch, reverse
from django.utils import timezone


@dataclass
class Col:
    label: str
    path: str | Callable  # dotted attribute path, or a function of the object
    kind: str = "text"     # text | strong | badge | date | money | bool | mono


@dataclass
class Action:
    key: str
    label: str
    run: Callable          # run(request, obj, reason) -> message
    perm: str
    when: Callable = lambda obj: True
    style: str = "gold"    # gold | quiet | danger
    reason: bool = False   # ask for a reason first
    ask: tuple = ()        # (label, hint): one extra input, read from POST "value"; gets its own form on the record page


@dataclass
class Section:
    key: str
    title: str
    group: str
    icon: str
    model: str
    perm: str
    columns: list
    detail: list
    title_path: str | Callable
    order: tuple = ("-pk",)
    related: tuple = ()
    search: tuple = ()
    filters: tuple = ()    # (query param, label, model field with choices)
    default: dict = field(default_factory=dict)
    actions: list = field(default_factory=list)
    links: Callable = lambda obj: []
    blurb: str = ""
    edit: tuple = ()          # fields staff with the change permission may edit in Control
    related_lists: list = field(default_factory=list)  # (title, section key, obj -> queryset)

    def get_model(self):
        from django.apps import apps
        return apps.get_model(self.model)


def resolve(obj, path):
    if callable(path):
        return path(obj)
    for part in path.split("."):
        if obj is None:
            return None
        obj = getattr(obj, part, None)
        if callable(obj) and not hasattr(obj, "all"):
            obj = obj()
    return obj


def _url(name, *args):
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return ""


# ── actions ──────────────────────────────────────────────────────────────

def _approve_registration(request, reg, reason):
    from apps.tournaments.api.toc.participants_service import TOCParticipantService
    TOCParticipantService.approve_registration(reg.tournament, reg.pk, request.user)
    return "Registration approved."


def _reject_registration(request, reg, reason):
    from apps.tournaments.api.toc.participants_service import TOCParticipantService
    TOCParticipantService.reject_registration(reg.tournament, reg.pk, request.user, reason=reason)
    return "Registration rejected."


def _verify_payment(request, payment, reason):
    from apps.tournaments.api.toc.payments_service import TOCPaymentsService
    TOCPaymentsService.verify_payment(payment.registration.tournament, payment.pk, verified_by=request.user)
    return "Payment verified. The registration is updated."


def _reject_payment(request, payment, reason):
    from apps.tournaments.api.toc.payments_service import TOCPaymentsService
    TOCPaymentsService.reject_payment(payment.registration.tournament, payment.pk, rejected_by=request.user, reason=reason)
    return "Payment rejected."


def _verify_org(request, org, reason):
    from apps.organizations.models.organization_profile import OrganizationProfile
    type(org).objects.filter(pk=org.pk).update(is_verified=True, verification_date=timezone.now())
    OrganizationProfile.objects.filter(organization=org).update(verification_requested_at=None)
    return f"{org.name} is now verified."


def _passport(status):
    def run(request, passport, reason):
        passport.verification_status = status
        passport.verified_by = request.user
        passport.verified_at = timezone.now()
        if reason:
            passport.verification_notes = reason
        passport.save(update_fields=["verification_status", "verified_by", "verified_at", "verification_notes", "updated_at"])
        return "Game passport verified." if status == "VERIFIED" else "Game passport flagged."
    return run


def _report(new_state):
    def run(request, report, reason):
        from apps.moderation.services.reports_service import triage_report
        profile = getattr(request.user, "profile", None)
        result = triage_report(report.pk, new_state=new_state, actor_id=getattr(profile, "pk", None),
                               meta={"note": reason} if reason else None)
        if not result.get("transitioned"):
            raise ValueError(f"A report that is {report.state} cannot move to {new_state}.")
        return f"Report marked {new_state}."
    return run


def _kyc_approve(request, record, reason):
    record.approve(reviewed_by=request.user, verified_name=record.verified_name or "Name Required",
                   verified_dob=record.verified_dob, verified_nationality=record.verified_nationality or "Nationality Required")
    return "Identity approved."


def _kyc_reject(request, record, reason):
    record.reject(reviewed_by=request.user, reason=reason or "Rejected by staff")
    return "Identity check rejected."


def _guard_account(request, user):
    if user.pk == request.user.pk:
        raise ValueError("You cannot do this to your own account.")
    if user.is_superuser:
        raise ValueError("Super admin accounts can only be changed in the Database.")


def _account_off(request, user, reason):
    _guard_account(request, user)
    type(user).objects.filter(pk=user.pk).update(is_active=False)  # signs them out: inactive users fail session auth
    return f"{user.username} can no longer sign in."


def _account_on(request, user, reason):
    _guard_account(request, user)
    type(user).objects.filter(pk=user.pk).update(is_active=True)
    return f"{user.username} can sign in again."


def _send_reset(request, user, reason):
    from apps.accounts.emails import normalize_from_email
    from apps.accounts.forms import UnifiedPasswordResetForm
    _guard_account(request, user)
    form = UnifiedPasswordResetForm({"email": user.email})
    if not form.is_valid() or not list(form.get_users(user.email)):
        raise ValueError("This account has no usable email, so no link can be sent.")
    form.save(request=request, use_https=request.is_secure(), from_email=normalize_from_email(None),
              email_template_name="account/password_reset_email.txt", subject_template_name="account/password_reset_subject.txt")
    return f"Password link sent to {user.email}."


def _feature(on):
    def run(request, tournament, reason):
        type(tournament).objects.filter(pk=tournament.pk).update(is_featured=on)
        return "Now featured on the home page." if on else "No longer featured."
    return run


# Only super admins pass this check: nobody can be granted a permission that does not exist.
SUPER_ADMIN = "control.super_admin"


def _whole_number(request, *, allow_empty=False):
    raw = request.POST.get("value", "").strip().replace(",", "")
    if not raw and allow_empty:
        return None
    try:
        return int(raw)
    except ValueError:
        raise ValueError("Type a whole number.")


def _adjust_coins(request, user, reason):
    from apps.economy.fortress_services import FortressError, fortress_airdrop, fortress_clawback
    from apps.economy.services import wallet_for

    amount = _whole_number(request)
    if not amount or abs(amount) > 1_000_000:
        raise ValueError("Type how many coins, from -1,000,000 to 1,000,000 (not 0). Use a minus sign to take coins away.")
    wallet_for(user.profile)  # a player who never opened their wallet has none yet
    try:
        if amount > 0:
            result = fortress_airdrop(user.username, amount, reason[:150], request.user)
        else:
            result = fortress_clawback(user.username, -amount, reason[:150], request.user)
    except FortressError as exc:
        raise ValueError(str(exc))
    verb = f"Added {amount:,} coins to" if amount > 0 else f"Took {-amount:,} coins from"
    return f"{verb} {user.username}. New balance: {result['new_user_balance']:,}."


def _suspend(request, user, reason):
    from apps.moderation.blocking import end_sessions
    from apps.moderation.services.sanctions_service import create_sanction

    _guard_account(request, user)
    if user.is_staff and not request.user.is_superuser:
        raise ValueError("Only a super admin can suspend a staff member.")
    days = _whole_number(request, allow_empty=True)
    if days is not None and not 1 <= days <= 3650:
        raise ValueError("Days must be from 1 to 3650, or empty for a ban with no end date.")
    ends_at = timezone.now() + timedelta(days=days) if days else None
    create_sanction(user.profile.pk, type="suspend" if days else "ban", scope="global", reason_code="control",
                    ends_at=ends_at, notes={"reason": reason, "by": request.user.username},
                    issued_by=getattr(getattr(request.user, "profile", None), "pk", None))
    end_sessions(user)  # signed out everywhere now; sign-in is refused until the end date
    return f"{user.username} is suspended for {days} day{'s' if days != 1 else ''}." if days else f"{user.username} is banned until a moderator lifts it."


def _reset_two_factor(request, user, reason):
    from .models import StaffTwoFactor
    if user.pk == request.user.pk:
        raise ValueError("Make new recovery codes on Your security instead.")
    if not StaffTwoFactor.objects.filter(user=user).delete()[0]:
        raise ValueError(f"{user.username} has not set up two-step sign-in.")
    return f"{user.username} sets up two-step sign-in again at their next visit."


def _coins(user):
    wallet = getattr(getattr(user, "profile", None), "dc_wallet", None)
    return f"{int(wallet.cached_balance):,}" if wallet else "0"


def _blocked(user):
    from apps.moderation.blocking import active_block
    block = active_block(user.pk)
    if not block:
        return "No"
    kind, ends_at = block
    return f"{'Suspended until ' + timezone.localtime(ends_at).strftime('%d %b %Y') if ends_at else 'Banned'}"


def _sanction_user(sanction):
    from apps.user_profile.models import UserProfile
    profile = UserProfile.objects.filter(pk=sanction.subject_profile_id).select_related("user").first()
    return profile.user if profile else None


def _revoke_sanction(request, sanction, reason):
    from apps.moderation.services.sanctions_service import revoke_sanction
    profile = getattr(request.user, "profile", None)
    result = revoke_sanction(sanction.pk, revoked_by=getattr(profile, "pk", None), notes={"note": reason} if reason else None)
    if not result.get("revoked"):
        raise ValueError("This sanction was already lifted.")
    return "Sanction lifted."


def _qs(label, **lookups):
    def get(obj):
        from django.apps import apps
        return apps.get_model(label)._default_manager.filter(**{k: (v(obj) if callable(v) else v) for k, v in lookups.items()})
    return get


def _user_teams(user):
    from apps.organizations.models import Team, TeamMembership
    return Team.objects.filter(pk__in=TeamMembership.objects.filter(user=user, status="ACTIVE").values("team_id"))


def _team_players(team):
    from django.contrib.auth import get_user_model
    from apps.organizations.models import TeamMembership
    return get_user_model().objects.filter(pk__in=TeamMembership.objects.filter(team=team, status="ACTIVE").values("user_id"))


PENDING_REG = {"pending", "submitted", "needs_review", "payment_submitted"}
PENDING_PAY = {"pending", "submitted"}


# ── sections ─────────────────────────────────────────────────────────────

SECTIONS = [
    Section(
        key="tournaments", title="Tournaments", group="Events", icon="trophy",
        model="tournaments.Tournament", perm="tournaments.view_tournament",
        blurb="Every tournament. Run a live event from its TOC.",
        related=("game", "organizer"), order=("-tournament_start",),
        search=("name", "slug", "organizer__username"),
        filters=(("status", "Status", "status"), ("format", "Format", "format")),
        columns=[Col("Tournament", "name", "strong"), Col("Game", "game.display_name"), Col("Status", "status", "badge"),
                 Col("Starts", "tournament_start", "date"), Col("Slots", lambda t: f"{t.max_participants}")],
        title_path="name",
        detail=[Col("Game", "game.display_name"), Col("Status", "status", "badge"), Col("Format", "get_format_display"),
                Col("Players", "get_participation_type_display"), Col("Organizer", "organizer.username"),
                Col("Registration opens", "registration_start", "date"), Col("Registration closes", "registration_end", "date"),
                Col("Starts", "tournament_start", "date"), Col("Slots", "max_participants"), Col("Entry fee", "entry_fee_amount", "money"),
                Col("Prize pool", "prize_pool", "money"), Col("Official", "is_official", "bool"), Col("Featured", "is_featured", "bool")],
        actions=[
            Action("feature", "Feature on home page", _feature(True), "tournaments.change_tournament", lambda t: not t.is_featured, style="quiet"),
            Action("unfeature", "Stop featuring", _feature(False), "tournaments.change_tournament", lambda t: t.is_featured, style="quiet"),
        ],
        links=lambda t: [("Open TOC", _url("toc:hub", t.slug)), ("Public page", _url("tournaments:detail", t.slug))],
        edit=("name", "is_official", "is_featured", "stream_youtube_url", "stream_twitch_url", "contact_email"),
        related_lists=[("Latest sign-ups", "registrations", _qs("tournaments.Registration", tournament=lambda t: t)),
                       ("Matches", "matches", _qs("tournaments.Match", tournament=lambda t: t))],
    ),
    Section(
        key="registrations", title="Registrations", group="Events", icon="user-check",
        model="tournaments.Registration", perm="tournaments.view_registration",
        blurb="Who signed up for what. Approve or reject the ones waiting.",
        related=("tournament", "user"), order=("-created_at",),
        search=("user__username", "tournament__name", "registration_number"),
        filters=(("status", "Status", "status"),),
        default={"status": ",".join(sorted(PENDING_REG))},
        columns=[Col("Player", lambda r: r.user.username if r.user else f"Team {r.team_id}", "strong"),
                 Col("Tournament", "tournament.name"), Col("Status", "status", "badge"), Col("Signed up", "created_at", "date")],
        title_path=lambda r: f"{r.user.username if r.user else f'Team {r.team_id}'} in {r.tournament.name}",
        detail=[Col("Player", "user.username"), Col("Tournament", "tournament.name"), Col("Status", "status", "badge"),
                Col("Registration number", "registration_number", "mono"), Col("Checked in", "checked_in", "bool"),
                Col("Slot", "slot_number"), Col("Seed", "seed"), Col("Signed up", "created_at", "date")],
        actions=[
            Action("approve", "Approve", _approve_registration, "tournaments.change_registration", lambda r: r.status in PENDING_REG),
            Action("reject", "Reject", _reject_registration, "tournaments.change_registration",
                   lambda r: r.status in PENDING_REG, style="danger", reason=True),
        ],
        links=lambda r: [("Open in TOC", _url("toc:hub", r.tournament.slug))],
        related_lists=[("Payments", "payments", _qs("tournaments.Payment", registration=lambda r: r))],
    ),
    Section(
        key="payments", title="Payment checks", group="Events", icon="receipt",
        model="tournaments.Payment", perm="tournaments.view_payment",
        blurb="Entry fees sent by bKash, Nagad, Rocket or bank. Check the proof, then verify or reject.",
        related=("registration__tournament", "registration__user"), order=("-submitted_at",),
        search=("transaction_id", "registration__user__username", "registration__tournament__name", "payer_account_number"),
        filters=(("status", "Status", "status"), ("payment_method", "Method", "payment_method")),
        default={"status": "pending,submitted"},
        columns=[Col("Player", lambda p: getattr(p.registration.user, "username", "—"), "strong"),
                 Col("Tournament", "registration.tournament.name"), Col("Method", "get_payment_method_display"),
                 Col("Amount", "amount", "money"), Col("Transaction", "transaction_id", "mono"), Col("Status", "status", "badge"),
                 Col("Sent", "submitted_at", "date")],
        title_path=lambda p: f"{getattr(p.registration.user, 'username', 'Payment')} paid {p.amount:,.0f}",
        detail=[Col("Player", "registration.user.username"), Col("Tournament", "registration.tournament.name"),
                Col("Method", "get_payment_method_display"), Col("Amount", "amount", "money"),
                Col("Transaction ID", "transaction_id", "mono"), Col("Sender number", "payer_account_number", "mono"),
                Col("Status", "status", "badge"), Col("Sent", "submitted_at", "date"), Col("Note", "note"),
                Col("Proof", lambda p: (p.proof_image or p.payment_proof or None), "image"),
                Col("Rejected because", "reject_reason"), Col("Checked by", lambda p: p.verified_by or p.rejected_by)],
        actions=[
            Action("verify", "Verify payment", _verify_payment, "tournaments.change_payment", lambda p: p.status in PENDING_PAY),
            Action("reject", "Reject", _reject_payment, "tournaments.change_payment",
                   lambda p: p.status in PENDING_PAY, style="danger", reason=True),
        ],
        links=lambda p: [("Open in TOC", _url("toc:hub", p.registration.tournament.slug))],
    ),
    Section(
        key="matches", title="Matches", group="Events", icon="sword",
        model="tournaments.Match", perm="tournaments.view_match",
        blurb="Every match. Scores are entered in the TOC.",
        related=("tournament",), order=("-scheduled_time",),
        search=("participant1_name", "participant2_name", "tournament__name"),
        filters=(("state", "State", "state"),),
        columns=[Col("Match", lambda m: f"{m.participant1_name or 'TBD'} vs {m.participant2_name or 'TBD'}", "strong"),
                 Col("Tournament", "tournament.name"), Col("Score", lambda m: f"{m.participant1_score} – {m.participant2_score}"),
                 Col("State", "state", "badge"), Col("Time", "scheduled_time", "date")],
        title_path=lambda m: f"{m.participant1_name or 'TBD'} vs {m.participant2_name or 'TBD'}",
        detail=[Col("Tournament", "tournament.name"), Col("Round", "round_number"), Col("Match", "match_number"),
                Col("Score", lambda m: f"{m.participant1_score} – {m.participant2_score}"), Col("State", "state", "badge"),
                Col("Best of", "best_of"), Col("Scheduled", "scheduled_time", "date"), Col("Started", "started_at", "date"),
                Col("Finished", "completed_at", "date")],
        links=lambda m: [("Open in TOC", _url("toc:hub", m.tournament.slug))],
        edit=("stream_url",),
    ),
    Section(
        key="disputes", title="Disputes", group="Safety", icon="gavel",
        model="tournaments.DisputeRecord", perm="tournaments.view_disputerecord",
        blurb="Players who disagree with a result. Resolve them in the TOC.",
        related=("opened_by_user", "submission__match__tournament"), order=("-opened_at",),
        search=("description", "opened_by_user__username"),
        filters=(("status", "Status", "status"), ("reason_code", "Reason", "reason_code")),
        default={"status": "open,under_review,escalated"},
        columns=[Col("Opened by", "opened_by_user.username", "strong"), Col("Reason", "get_reason_code_display"),
                 Col("Status", "status", "badge"), Col("Opened", "opened_at", "date")],
        title_path=lambda d: f"Dispute #{d.pk}",
        detail=[Col("Opened by", "opened_by_user.username"), Col("Reason", "get_reason_code_display"), Col("Status", "status", "badge"),
                Col("What they say", "description"), Col("Resolution", "resolution_notes"), Col("Opened", "opened_at", "date"),
                Col("Resolved", "resolved_at", "date")],
        links=lambda d: [("Open in TOC", _url("toc:hub", d.submission.match.tournament.slug))] if getattr(d.submission, "match", None) else [],
    ),
    Section(
        key="users", title="Users", group="People", icon="user",
        model="accounts.User", perm="accounts.view_user",
        blurb="Every account. Open one to see its details.",
        order=("-date_joined",), search=("username", "email"),
        columns=[Col("Username", "username", "strong"), Col("Email", "email"), Col("Joined", "date_joined", "date"),
                 Col("Last seen", "last_login", "date"), Col("Active", "is_active", "bool")],
        title_path="username",
        detail=[Col("Username", "username"), Col("Email", "email"), Col("Email confirmed", "is_verified", "bool"),
                Col("Joined", "date_joined", "date"), Col("Last sign-in", "last_login", "date"), Col("Active", "is_active", "bool"),
                Col("Staff roles", lambda u: ", ".join(u.groups.values_list("name", flat=True)) or ("Super admin" if u.is_superuser else "None")),
                Col("Coins", _coins, "mono"), Col("Suspended or banned", _blocked)],
        filters=(("is_active", "Can sign in", "is_active"),),
        actions=[
            Action("reset", "Send password link", _send_reset, "accounts.change_user",
                   lambda u: u.is_active and not u.is_superuser and bool(u.email), style="quiet"),
            Action("off", "Turn off account", _account_off, "accounts.change_user",
                   lambda u: u.is_active and not u.is_superuser, style="danger", reason=True),
            Action("on", "Turn account back on", _account_on, "accounts.change_user", lambda u: not u.is_active and not u.is_superuser),
            Action("2fa", "Reset two-step sign-in", _reset_two_factor, SUPER_ADMIN, lambda u: u.is_staff, style="quiet"),
            Action("coins", "Change coins", _adjust_coins, SUPER_ADMIN, lambda u: u.is_active, reason=True,
                   ask=("Coins", "Positive adds coins from the treasury; a minus sign takes them back, e.g. -50.")),
            Action("suspend", "Suspend or ban", _suspend, "moderation.change_moderationsanction",
                   lambda u: u.is_active and not u.is_superuser, style="danger", reason=True,
                   ask=("Days", "How many days. Leave empty to ban until a moderator lifts it.")),
        ],
        links=lambda u: [("Public profile", _url("user_profile:public_profile", u.username))],
        edit=("first_name", "last_name", "email", "is_verified"),
        related_lists=[
            ("Sign-ups", "registrations", _qs("tournaments.Registration", user=lambda u: u)),
            ("Teams", "teams", _user_teams),
            ("Game passports", "passports", _qs("user_profile.GameProfile", user=lambda u: u)),
            ("Coin history", "coins", _qs("economy.DeltaCrownTransaction", wallet__profile__user=lambda u: u)),
            ("Sanctions", "sanctions", lambda u: apps.get_model("moderation", "ModerationSanction").objects.filter(
                subject_profile_id__in=apps.get_model("user_profile", "UserProfile").objects.filter(user=u).values("pk"))),
        ],
    ),
    Section(
        key="teams", title="Teams", group="People", icon="users-three",
        model="organizations.Team", perm="organizations.view_team",
        blurb="Every team.",
        related=("organization", "created_by"), order=("-created_at",), search=("name", "tag", "slug"),
        filters=(("status", "Status", "status"),),
        columns=[Col("Team", "name", "strong"), Col("Tag", "tag", "mono"), Col("Organization", "organization.name"),
                 Col("Status", "status", "badge"), Col("Created", "created_at", "date")],
        title_path="name",
        detail=[Col("Tag", "tag", "mono"), Col("Organization", "organization.name"), Col("Owner", "created_by.username"),
                Col("Region", "region"), Col("Status", "status", "badge"), Col("Recruiting", "is_recruiting", "bool"),
                Col("Roster locked", "roster_locked", "bool"), Col("Created", "created_at", "date")],
        links=lambda t: [("Team page", t.get_absolute_url())],
        edit=("name", "tag", "region", "status", "is_recruiting", "roster_locked", "is_featured"),
        related_lists=[("Players", "users", _team_players)],
    ),
    Section(
        key="organizations", title="Organizations", group="People", icon="buildings",
        model="organizations.Organization", perm="organizations.view_organization",
        blurb="Clubs that own teams. Verify the ones that asked.",
        related=("ceo",), order=("-created_at",), search=("name", "slug"),
        filters=(("is_verified", "Verified", "is_verified"),),
        columns=[Col("Organization", "name", "strong"), Col("Owner", "ceo.username"), Col("Verified", "is_verified", "bool"),
                 Col("Created", "created_at", "date")],
        title_path="name",
        detail=[Col("Owner", "ceo.username"), Col("Verified", "is_verified", "bool"), Col("Verified on", "verification_date", "date"),
                Col("Website", "website"), Col("Created", "created_at", "date")],
        actions=[Action("verify", "Verify organization", _verify_org, "organizations.change_organization", lambda o: not o.is_verified)],
        links=lambda o: [("Organization page", o.get_absolute_url())],
        edit=("name", "website", "twitter", "description"),
        related_lists=[("Teams", "teams", _qs("organizations.Team", organization=lambda o: o))],
    ),
    Section(
        key="passports", title="Game passports", group="People", icon="identification-card",
        model="user_profile.GameProfile", perm="user_profile.view_gameprofile",
        blurb="In-game IDs players linked. Verify real ones, flag fakes.",
        related=("user", "game"), order=("-created_at",), search=("ign", "in_game_name", "user__username"),
        filters=(("verification_status", "Check", "verification_status"),),
        columns=[Col("Player", "user.username", "strong"), Col("Game", "game.display_name"), Col("In-game name", "in_game_name"),
                 Col("Check", "verification_status", "badge"), Col("Added", "created_at", "date")],
        title_path=lambda g: f"{g.user.username} on {g.game.display_name}",
        detail=[Col("Player", "user.username"), Col("Game", "game.display_name"), Col("In-game name", "in_game_name"),
                Col("ID", "ign", "mono"), Col("Rank", "rank_name"), Col("Check", "verification_status", "badge"),
                Col("Notes", "verification_notes"), Col("Checked on", "verified_at", "date")],
        edit=("in_game_name", "ign", "rank_name", "verification_notes"),
        actions=[
            Action("verify", "Verify", _passport("VERIFIED"), "user_profile.change_gameprofile", lambda g: g.verification_status != "VERIFIED"),
            Action("flag", "Flag as fake", _passport("FLAGGED"), "user_profile.change_gameprofile",
                   lambda g: g.verification_status != "FLAGGED", style="danger", reason=True),
        ],
    ),
    Section(
        key="reports", title="Reports", group="Safety", icon="flag",
        model="moderation.AbuseReport", perm="moderation.view_abusereport",
        blurb="Players reported for abuse or cheating.",
        order=("-created_at",), search=("category", "ref_type"),
        filters=(("state", "State", "state"),), default={"state": "open"},
        columns=[Col("Category", "category", "strong"), Col("About", lambda r: f"{r.ref_type} #{r.ref_id}"),
                 Col("Priority", "priority"), Col("State", "state", "badge"), Col("Reported", "created_at", "date")],
        title_path=lambda r: f"Report #{r.pk}: {r.category}",
        detail=[Col("Category", "category"), Col("About", lambda r: f"{r.ref_type} #{r.ref_id}"), Col("Priority", "priority"),
                Col("State", "state", "badge"), Col("Reported", "created_at", "date")],
        actions=[
            Action("triage", "Start review", _report("triaged"), "moderation.change_abusereport", lambda r: r.state == "open", style="quiet"),
            Action("resolve", "Resolve", _report("resolved"), "moderation.change_abusereport", lambda r: r.state == "triaged", reason=True),
            Action("reject", "Dismiss", _report("rejected"), "moderation.change_abusereport", lambda r: r.state == "triaged", style="danger", reason=True),
        ],
    ),
    Section(
        key="identity", title="Identity checks", group="People", icon="identification-badge",
        model="user_profile.VerificationRecord", perm="user_profile.view_verificationrecord",
        blurb="Players who sent an ID to claim prizes. Compare the photos, then approve or reject.",
        related=("user_profile__user",), order=("-submitted_at",), search=("user_profile__user__username", "verified_name"),
        filters=(("status", "Status", "status"),), default={"status": "pending"},
        columns=[Col("Player", "user_profile.user.username", "strong"), Col("Name on ID", "verified_name"),
                 Col("Status", "status", "badge"), Col("Sent", "submitted_at", "date")],
        title_path=lambda k: f"Identity check for {k.user_profile.user.username}",
        detail=[Col("Player", "user_profile.user.username"), Col("Name on ID", "verified_name"), Col("Date of birth", "verified_dob"),
                Col("Nationality", "verified_nationality"), Col("Status", "status", "badge"), Col("Sent", "submitted_at", "date"),
                Col("ID front", "id_document_front", "image"), Col("ID back", "id_document_back", "image"),
                Col("Selfie with ID", "selfie_with_id", "image"), Col("Rejected because", "rejection_reason")],
        actions=[
            Action("approve", "Approve", _kyc_approve, "user_profile.change_verificationrecord", lambda k: k.status == "pending"),
            Action("reject", "Reject", _kyc_reject, "user_profile.change_verificationrecord",
                   lambda k: k.status == "pending", style="danger", reason=True),
        ],
    ),
    Section(
        key="deletions", title="Account deletions", group="People", icon="user-minus",
        model="accounts.AccountDeletionRequest", perm="accounts.view_accountdeletionrequest",
        blurb="Accounts that asked to be deleted. They are removed automatically on the date shown unless the player cancels.",
        related=("user",), order=("scheduled_for",), search=("user__username",),
        filters=(("status", "Status", "status"),), default={"status": "SCHEDULED"},
        columns=[Col("Player", "user.username", "strong"), Col("Status", "status", "badge"),
                 Col("Asked", "requested_at", "date"), Col("Deleted on", "scheduled_for", "date")],
        title_path=lambda d: f"Deletion of {d.user.username}",
        detail=[Col("Player", "user.username"), Col("Status", "status", "badge"), Col("Asked", "requested_at", "date"),
                Col("Deleted on", "scheduled_for", "date"), Col("Reason", "reason")],
    ),
    Section(
        key="sanctions", title="Sanctions", group="Safety", icon="prohibit",
        model="moderation.ModerationSanction", perm="moderation.view_moderationsanction",
        blurb="Bans, suspensions and mutes.",
        order=("-created_at",), search=("reason_code", "notes"),
        filters=(("type", "Type", "type"),),
        columns=[Col("Type", "type", "badge"), Col("Player profile", "subject_profile_id", "mono"), Col("Reason", "reason_code"),
                 Col("Starts", "starts_at", "date"), Col("Ends", "ends_at", "date")],
        title_path=lambda s: f"{s.get_type_display()} #{s.pk}",
        detail=[Col("Type", "type", "badge"), Col("Scope", "get_scope_display"), Col("Reason", "reason_code"), Col("Notes", "notes"),
                Col("Starts", "starts_at", "date"), Col("Ends", "ends_at", "date"), Col("Revoked", "revoked_at", "date")],
        actions=[Action("revoke", "Lift sanction", _revoke_sanction, "moderation.change_moderationsanction",
                        lambda s: s.revoked_at is None, style="quiet", reason=True)],
        links=lambda s: [(f"Player: {u.username}", reverse("control:section_detail", args=["users", u.pk]))] if (u := _sanction_user(s)) else [],
    ),
    Section(
        key="coins", title="Coin ledger", group="Money", icon="coins",
        model="economy.DeltaCrownTransaction", perm="economy.view_deltacrowntransaction",
        blurb="Every coin that moved, newest first. Change a player's coins from their page under People › Users.",
        related=("wallet__profile__user", "created_by"), order=("-created_at",),
        search=("wallet__profile__user__username", "note"), filters=(("reason", "Kind", "reason"),),
        columns=[Col("Player", "wallet.profile.user.username", "strong"), Col("Coins", "amount", "mono"),
                 Col("Kind", "reason", "badge"), Col("Note", "note"), Col("When", "created_at", "date")],
        title_path=lambda t: f"{t.amount:+,} coins #{t.pk}",
        detail=[Col("Player", "wallet.profile.user.username"), Col("Coins", "amount", "mono"), Col("Balance after", "cached_balance_after", "mono"),
                Col("Kind", "get_reason_display"), Col("Note", "note"), Col("By", "created_by.username"), Col("When", "created_at", "date")],
        links=lambda t: [("Player", reverse("control:section_detail", args=["users", t.wallet.profile.user_id]))],
    ),
]

def _change_text(entry):
    return entry.get_change_message() or {1: "Added", 2: "Changed", 3: "Deleted"}.get(entry.action_flag, "")


SECTIONS.append(Section(
    key="activity", title="Activity", group="System", icon="clock-counter-clockwise",
    model="admin.LogEntry", perm="admin.view_logentry",
    blurb="Every change staff made, in Control or the Database, newest first.",
    related=("user", "content_type"), order=("-action_time",), search=("object_repr", "user__username", "change_message"),
    filters=(("action_flag", "Type", "action_flag"),),
    columns=[Col("Who", "user.username", "strong"), Col("What", "object_repr"), Col("Change", _change_text),
             Col("When", "action_time", "date")],
    title_path=lambda e: f"{e.user.username}: {e.object_repr}",
    detail=[Col("Who", "user.username"), Col("Item", "object_repr"), Col("Kind", lambda e: e.content_type.name.capitalize() if e.content_type else ""),
            Col("Change", _change_text), Col("When", "action_time", "date")],
))

BY_KEY = {s.key: s for s in SECTIONS}
