"""OwnLobby Control: the staff panel. One door (/admin/), menus by role, a real-visitor counter.

The raw Django admin stays available as "Database" for superusers and staff with model permissions.
"""
import hashlib
import re
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from functools import wraps

from django.contrib import admin
from django.contrib.auth.views import redirect_to_login
from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.tournaments.services.clip_submission_service import client_ip
from deltacrown.admin_callbacks import _needs_action

from urllib.parse import quote

from . import twofactor
from .models import DailyVisit, StaffTwoFactor
from .sections import BY_KEY, SECTIONS, resolve

BOT_UA = re.compile(
    r"bot|crawl|spider|slurp|preview|headless|lighthouse|python|curl|wget|httpclient|okhttp|"
    r"facebookexternalhit|whatsapp|telegram|discord|monitor|uptime",
    re.I,
)
PENDING_REGISTRATION = ["pending", "submitted", "needs_review", "payment_submitted"]


def _site_now():
    return timezone.localtime(timezone.now(), ZoneInfo(settings.TIME_ZONE))


@csrf_exempt  # sent by navigator.sendBeacon, which cannot carry a CSRF token; it only records a visit
@require_POST
def hit(request):
    ua = request.META.get("HTTP_USER_AGENT", "")
    if not ua or BOT_UA.search(ua):
        return HttpResponse(status=204)
    day = _site_now().date()
    visitor = hashlib.sha256(f"{settings.SECRET_KEY}:{day}:{client_ip(request)}:{ua}".encode()).hexdigest()[:32]
    user = request.user if request.user.is_authenticated else None
    obj, created = DailyVisit.objects.get_or_create(
        day=day, visitor=visitor, defaults={"user": user, "landing": (request.POST.get("p") or "")[:200]},
    )
    if not created and user and not obj.user_id:  # a guest who signed in later the same day
        DailyVisit.objects.filter(pk=obj.pk).update(user=user)
    return HttpResponse(status=204)


def _link(name, query=""):
    try:
        return reverse(name) + query
    except NoReverseMatch:
        return ""


def _visitors(today):
    start = today - timedelta(days=13)
    rows = {
        r["day"]: r
        for r in DailyVisit.objects.filter(day__gte=start)
        .values("day").annotate(total=Count("id"), signed=Count("id", filter=Q(user__isnull=False)))
    }
    series = []
    for i in range(14):
        d = start + timedelta(days=i)
        r = rows.get(d, {})
        series.append({"day": d, "total": r.get("total", 0), "signed": r.get("signed", 0)})
    peak = max((s["total"] for s in series), default=0) or 1
    for s in series:
        s["pct"] = round(s["total"] * 100 / peak)
        s["signed_pct"] = round(s["signed"] * 100 / peak)
    week = series[-7:]
    prev_week = series[:7]
    week_total = sum(s["total"] for s in week)
    prev_total = sum(s["total"] for s in prev_week)
    top_pages = list(
        DailyVisit.objects.filter(day__gt=today - timedelta(days=7)).exclude(landing="")
        .values("landing").annotate(c=Count("id")).order_by("-c")[:6]
    )
    return {
        "series": series,
        "today": series[-1]["total"],
        "today_signed": series[-1]["signed"],
        "yesterday": series[-2]["total"],
        "week": week_total,
        "week_change": (round((week_total - prev_total) * 100 / prev_total) if prev_total else None),
        "month": DailyVisit.objects.filter(day__gt=today - timedelta(days=30)).count(),
        "top_pages": top_pages,
    }


def nav_groups(user):
    """Menu for this person: only the sections their role may open."""
    groups = {}
    for section in SECTIONS:
        if user.has_perm(section.perm):
            groups.setdefault(section.group, []).append(
                {"key": section.key, "label": section.title, "icon": section.icon, "url": reverse("control:section", args=[section.key])})
    if user.has_perm("tournaments.add_registration") and user.has_perm("accounts.add_user"):
        groups.setdefault("Events", []).append(
            {"key": "add_player", "label": "Add a player", "icon": "user-plus", "url": reverse("control:add_player")})
    if user.is_superuser:  # coin wallets and payouts live in Fortress; roles and system pages are super admin only
        groups.setdefault("Money", []).append(
            {"key": "fortress", "label": "Wallets and payouts", "icon": "vault", "url": _link("economy:fortress_dashboard")})
        groups.setdefault("System", []).insert(0, {"key": "staff", "label": "Staff and roles", "icon": "shield-check", "url": reverse("control:staff")})
        groups["System"] += [
            {"key": "maintenance", "label": "Maintenance", "icon": "wrench", "url": _link("maintenance:panel")},
        ]
    for items in groups.values():
        items[:] = [item for item in items if item["url"]]
    order = ["Events", "Money", "People", "Safety", "System"]
    return sorted(groups.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99)


def _queue_counts(user):
    """{menu url: waiting count} for the review queues this person may work. Cached a minute per person."""
    from django.core.cache import cache
    from apps.tournaments.models import Registration

    key = f"control:queues:{user.pk}"
    counts = cache.get(key)
    if counts is None:
        pending = Registration.objects.filter(status__in=PENDING_REGISTRATION).count() if user.has_perm(BY_KEY["registrations"].perm) else 0
        counts = {row["url"].split("?")[0]: row["count"] for row in _needs_action(pending, user)}
        cache.set(key, counts, 60)
    return counts


def _chrome(request, active=""):
    """What every Control page needs for its menu."""
    nav = nav_groups(request.user)
    counts = _queue_counts(request.user)
    for _, items in nav:
        for item in items:
            item["count"] = counts.get(item["url"], 0)
    return {"nav": nav, "active": active, "can_open_database": request.user.is_superuser}


def staff_only(view):
    """Signed-out people go to the site sign-in; signed-in people who are not staff get a plain 404."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse("account:login"))
        if not (request.user.is_active and request.user.is_staff):
            raise Http404
        return view(request, *args, **kwargs)
    return wrapped


def staff_required(view):
    """Staff only, and the authenticator-app step must be done in this session."""
    @staff_only
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if twofactor.required() and not twofactor.is_passed(request):
            return redirect(f"{reverse('control:two_factor')}?next={quote(request.get_full_path())}")
        return view(request, *args, **kwargs)
    return wrapped


@staff_required
def admin_entry(request):
    """/admin/ is the one door: Control for everyone on staff; ?db=1 opens the Database home."""
    if request.GET.get("db") is not None and request.user.is_superuser:
        return admin.site.admin_view(admin.site.index)(request)
    return redirect("control:overview")


def admin_login(request):
    """Django admin sign-in goes through the site sign-in, which is rate limited."""
    if request.user.is_authenticated:
        if not request.user.is_staff:
            raise Http404
        return redirect("control:overview")  # staff who are not super admins work in Control, not the Database
    return redirect_to_login(request.GET.get("next") or reverse("control:overview"), reverse("account:login"))


@staff_required
def overview(request):
    from apps.tournaments.models import Match, Registration, Tournament

    now = _site_now()
    today = now.date()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    User = get_user_model()

    pending_regs = Registration.objects.filter(status__in=PENDING_REGISTRATION).count()
    live = list(Tournament.objects.filter(status=Tournament.LIVE).select_related("game").order_by("tournament_start")[:6])
    upcoming = list(
        Tournament.objects.filter(
            status__in=[Tournament.PUBLISHED, Tournament.REGISTRATION_OPEN, Tournament.REGISTRATION_CLOSED],
            tournament_start__gte=now - timedelta(days=1),
        ).select_related("game").order_by("tournament_start")[:5]
    )
    matches = Match.objects.filter(is_deleted=False).aggregate(
        today=Count("id", filter=Q(scheduled_time__gte=day_start, scheduled_time__lt=day_start + timedelta(days=1))),
        live=Count("id", filter=Q(state=Match.LIVE)),
    )
    new_users = User.objects.aggregate(
        today=Count("id", filter=Q(date_joined__gte=day_start)),
        week=Count("id", filter=Q(date_joined__gte=day_start - timedelta(days=6))),
        total=Count("id", filter=Q(is_active=True)),
    )
    hour = now.hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"

    context = {
        "greeting": f"{greeting}, {request.user.get_short_name() or request.user.username}",
        "now": now,
        "needs": _needs_action(pending_regs, request.user),
        "visitors": _visitors(today),
        "live": live,
        "upcoming": upcoming,
        "matches": matches,
        "new_users": new_users,
        "recent_users": User.objects.order_by("-date_joined").only("username", "date_joined")[:6],
        **_chrome(request, "overview"),
        "create_url": _link("tournaments:create"),
    }
    return render(request, "staffconsole/overview.html", context)


# ── sections: list, detail, actions ──────────────────────────────────────

TONES = {
    "good": {"verified", "confirmed", "completed", "resolved_for_submitter", "resolved_for_opponent", "resolved", "active",
             "approved", "auto_approved", "true", "registration_open", "published"},
    "warn": {"pending", "submitted", "needs_review", "payment_submitted", "open", "under_review", "triaged", "scheduled",
             "check_in", "ready", "pending_result", "draft", "registration_closed", "unverified", "suspend", "mute"},
    "bad": {"rejected", "cancelled", "disputed", "flagged", "failed", "escalated", "ban", "deleted", "suspended",
            "disbanded", "forfeit", "expired", "refunded", "false", "withdrawn", "disqualified"},
    "live": {"live"},
}


def _tone(raw):
    raw = str(raw).lower()
    return next((tone for tone, values in TONES.items() if raw in values), "")


def _cell(obj, col):
    """A value ready for the template: text, kind, and for badges a tone."""
    value = resolve(obj, col.path)
    out = {"kind": col.kind, "text": "", "tone": ""}
    if col.kind == "image":
        try:
            out["url"] = value.url if value else ""
        except ValueError:  # a file field with no file
            out["url"] = ""
        return out
    if value in (None, ""):
        out["text"] = "—"
        out["empty"] = True
        return out
    if col.kind == "badge":
        display = getattr(obj, f"get_{col.path}_display", None) if isinstance(col.path, str) else None
        out["text"] = display() if display else str(value).replace("_", " ").capitalize()
        out["tone"] = _tone(value)
    elif col.kind == "date":
        local = timezone.localtime(value, ZoneInfo(settings.TIME_ZONE)) if hasattr(value, "tzinfo") and value.tzinfo else value
        out["text"] = local.strftime("%d %b %Y, %I:%M %p").replace(" 0", " ") if hasattr(local, "hour") else local.strftime("%d %b %Y")
    elif col.kind == "bool":
        out["text"] = "Yes" if value else "No"
        out["tone"] = "good" if value else ""
    elif col.kind == "money":
        out["text"] = f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"
    else:
        out["text"] = str(value)
    return out


def _section(request, key):
    section = BY_KEY.get(key)
    if section is None or not request.user.has_perm(section.perm):
        raise Http404
    return section


def _filters(request, section, Model):
    """Filter groups for the page, and the lookups they add to the query."""
    groups, lookups = [], {}
    for param, label, field_name in section.filters:
        field = Model._meta.get_field(field_name)
        if field.choices:
            options = [(str(value), str(text)) for value, text in field.choices]
        else:  # booleans
            options = [("True", "Yes"), ("False", "No")]
        default = section.default.get(param, "")
        value = request.GET.get(param, default)
        if value and value != "all":
            values = value.split(",")
            if not field.choices:
                values = [v == "True" for v in values]
            lookups[f"{field_name}__in"] = values
        groups.append({"param": param, "label": label, "value": value if value != "all" else "",
                       "default": default, "options": options,
                       "current": dict(options).get(value, "")})  # one chosen option, shown on the "More" menu
    return groups, lookups


@staff_required
def section_list(request, key):
    from functools import reduce
    from operator import or_
    from django.core.paginator import Paginator

    section = _section(request, key)
    Model = section.get_model()
    qs = Model._default_manager.all()
    if section.related:
        qs = qs.select_related(*section.related)
    groups, lookups = _filters(request, section, Model)
    if lookups:
        qs = qs.filter(**lookups)
    q = request.GET.get("q", "").strip()
    if q and section.search:
        qs = qs.filter(reduce(or_, (Q(**{f"{f}__icontains": q}) for f in section.search)))
    page = Paginator(qs.order_by(*section.order), 25).get_page(request.GET.get("page"))
    bulk = [a for a in section.actions if request.user.has_perm(a.perm) and not a.ask]
    rows = [{
        "pk": obj.pk,
        "url": reverse("control:section_detail", args=[key, obj.pk]),
        "cells": [{"label": col.label, **_cell(obj, col)} for col in section.columns],
        "can_act": any(a.when(obj) for a in bulk),
    } for obj in page]
    keep = request.GET.copy()
    keep.pop("page", None)
    return render(request, "staffconsole/section_list.html", {
        **_chrome(request, key), "section": section, "rows": rows, "page": page, "groups": groups, "q": q,
        "bulk": bulk, "bulk_reason": any(a.reason for a in bulk), "querystring": keep.urlencode(),
    })


@staff_required
def section_detail(request, key, pk):
    from django.shortcuts import get_object_or_404

    section = _section(request, key)
    Model = section.get_model()
    qs = Model._default_manager.all()
    if section.related:
        qs = qs.select_related(*section.related)
    obj = get_object_or_404(qs, pk=pk)
    fields = [{"label": col.label, **_cell(obj, col)} for col in section.detail]
    actions = [a for a in section.actions if request.user.has_perm(a.perm) and a.when(obj)]
    return render(request, "staffconsole/section_detail.html", {
        **_chrome(request, key), "section": section, "obj": obj, "title": resolve(obj, section.title_path),
        "fields": [f for f in fields if f["kind"] != "image"],
        "images": [f for f in fields if f["kind"] == "image" and f["url"]],
        "actions": actions,
        "quick": [a for a in actions if not a.reason and not a.ask],
        "needs_reason": " or ".join(f"“{a.label}”" for a in actions if a.reason and not a.ask),
        "asks": [a for a in actions if a.ask],
        "links": [(label, url) for label, url in section.links(obj) if url],
        "database_url": _admin_change_url(obj) if request.user.is_superuser else "",
        "can_edit": bool(section.edit) and request.user.has_perm(section.perm.replace(".view_", ".change_")),
        "related": _related(request, section, obj),
    })


def _related(request, section, obj):
    """Small lists under a record, e.g. a player's sign-ups and teams."""
    out = []
    for title, key, get_qs in section.related_lists:
        target = BY_KEY[key]
        if not request.user.has_perm(target.perm):
            continue
        qs = get_qs(obj)
        if target.related:
            qs = qs.select_related(*target.related)
        rows = list(qs.order_by(*target.order)[:8])
        out.append({"title": title, "count": qs.count() if len(rows) == 8 else len(rows), "rows": [
            {"url": reverse("control:section_detail", args=[key, o.pk]),
             "cells": [{"label": c.label, **_cell(o, c)} for c in target.columns[:3]]} for o in rows]})
    return out


def _admin_change_url(obj):
    meta = obj._meta
    try:
        return reverse(f"admin:{meta.app_label}_{meta.model_name}_change", args=[obj.pk])
    except NoReverseMatch:  # not registered in the Database
        return ""


def _run(request, section, action, obj, reason):
    """Run one action and record it in the admin history, so staff work stays auditable."""
    message = action.run(request, obj, reason)
    model_admin = admin.site._registry.get(type(obj))
    if model_admin is not None:
        try:
            model_admin.log_change(request, obj, f"Control: {action.label}" + (f" ({reason})" if reason else ""))
        except Exception:  # the history entry must never undo work that already succeeded
            pass
    return message


@staff_required
@require_POST
def section_action(request, key, name):
    """Run an action on one item (from its page) or on many (ticked on the list)."""
    from django.contrib import messages
    from django.core.exceptions import PermissionDenied, ValidationError
    from django.db import transaction

    section = _section(request, key)
    action = next((a for a in section.actions if a.key == name), None)
    if action is None or not request.user.has_perm(action.perm):
        raise Http404
    reason = request.POST.get("reason", "").strip()[:500]
    back = request.POST.get("next") or reverse("control:section", args=[key])
    if not back.startswith("/control/"):
        back = reverse("control:section", args=[key])
    if action.reason and not reason:
        messages.error(request, f"Say why before you choose “{action.label}”. The player sees it.")
        return redirect(back)
    ids = [i for i in request.POST.getlist("ids") if i.isdigit()][:100]
    if not ids:
        messages.error(request, "Pick at least one row first.")
        return redirect(back)
    done, failed = 0, []
    for obj in section.get_model()._default_manager.filter(pk__in=ids):
        if not action.when(obj):
            failed.append(f"{obj}: not possible in its current state")
            continue
        try:
            with transaction.atomic():
                last = _run(request, section, action, obj, reason)
            done += 1
        except (ValidationError, ValueError, PermissionDenied) as exc:
            text = "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
            failed.append(f"{obj}: {text or 'not allowed'}")
    if done:
        messages.success(request, last if done == 1 else f"{action.label}: done for {done}.")
    for line in failed[:5]:
        messages.error(request, line)
    return redirect(back)


@staff_required
def add_player(request):
    """Add a player (new or existing) to a team and/or a tournament in one form."""
    from apps.organizations.models import Team
    from apps.tournaments.models import Tournament
    from apps.tournaments.services import player_enrollment

    if not (request.user.has_perm("tournaments.add_registration") and request.user.has_perm("accounts.add_user")):
        raise Http404
    closed = (Tournament.COMPLETED, Tournament.CANCELLED, Tournament.ARCHIVED)
    ctx = {
        **_chrome(request, "add_player"),
        # shortcut: full lists in plain selects; switch to a search box when they pass a few hundred rows.
        "teams": Team.objects.filter(status="ACTIVE").order_by("name").only("id", "name"),
        "tournaments": Tournament.objects.exclude(status__in=closed).select_related("game")
                       .order_by("-created_at").only("id", "name", "status", "participation_type", "game__display_name")[:200],
        "form": request.POST or request.GET,
    }
    if request.method == "POST":
        post = request.POST
        team = Team.objects.filter(pk=post.get("team")).first() if post.get("team", "").isdigit() else None
        tournament = (Tournament.objects.select_related("game").filter(pk=post.get("tournament")).first()
                      if post.get("tournament", "").isdigit() else None)
        try:
            result = player_enrollment.enroll(
                request.user, username=post.get("username", ""), email=post.get("email", ""),
                team=team, slot=post.get("slot", "STARTER"), tournament=tournament,
                game_id=post.get("game_id", ""), ign=post.get("ign", ""), confirm=post.get("confirm") == "on",
            )
        except player_enrollment.EnrollError as exc:
            ctx["error"] = str(exc)
            return render(request, "staffconsole/add_player.html", ctx)
        reg = result["registration"]
        query = f"?done={result['user'].pk}&new={int(result['created'])}"
        query += f"&team={team.pk}&joined={int(bool(result['joined_team']))}" if team else ""
        query += f"&tournament={tournament.pk}&reg={reg.status if reg else 'exists'}" if tournament else ""
        return redirect(reverse("control:add_player") + query)
    done = request.GET.get("done", "")
    if done.isdigit():
        ctx["done_user"] = get_user_model().objects.filter(pk=done).first()
    return render(request, "staffconsole/add_player.html", ctx)


# ── staff and roles (super admins only) ──────────────────────────────────

def _section_names_for(perms):
    """Which Control sections a set of permission strings opens."""
    return [s.title for s in SECTIONS if s.perm in perms]


@staff_required
def staff(request):
    from django.contrib import messages
    from django.contrib.auth.models import Group
    from apps.accounts.roles import LEGACY_GROUP_NAMES, ROLE_SUMMARIES, ensure_staff_roles

    if not request.user.is_superuser:
        raise Http404
    User = get_user_model()
    roles = ensure_staff_roles()

    if request.method == "POST":
        name = request.POST.get("role", "")
        group = roles.get(name) or (Group.objects.filter(name=name).first() if name in LEGACY_GROUP_NAMES else None)
        username = request.POST.get("username", "").strip().lstrip("@")
        person = User.objects.filter(username__iexact=username).first()
        if group is None or person is None:
            messages.error(request, f"No account called “{username}”." if group else "Pick a role first.")
        elif request.POST.get("do") == "remove":
            person.groups.remove(group)  # the accounts signal turns staff access off when no role is left
            _log_user(request, person, f"Control: removed role {group.name}")
            messages.success(request, f"{person.username} is no longer {group.name}.")
        elif not person.is_active:
            messages.error(request, f"{person.username}'s account is turned off. Turn it back on first.")
        else:
            person.groups.add(group)
            _log_user(request, person, f"Control: added role {group.name}")
            messages.success(request, f"{person.username} is now {group.name}. They see Control the next time they open /admin/.")
        return redirect("control:staff")

    perms_of = {}
    for group in Group.objects.filter(name__in=list(roles) + sorted(LEGACY_GROUP_NAMES)).prefetch_related("permissions__content_type"):
        perms_of[group.name] = {f"{p.content_type.app_label}.{p.codename}" for p in group.permissions.all()}
    members = {}
    for user in User.objects.filter(groups__name__in=perms_of.keys(), is_active=True).distinct().prefetch_related("groups"):
        for g in user.groups.all():
            members.setdefault(g.name, []).append(user)
    role_rows = [{"name": name, "summary": ROLE_SUMMARIES.get(name, ""), "opens": _section_names_for(perms_of.get(name, set())),
                  "members": members.get(name, [])} for name in roles]
    legacy_rows = [{"name": name, "members": members[name]} for name in sorted(LEGACY_GROUP_NAMES) if members.get(name)]
    return render(request, "staffconsole/staff.html", {
        **_chrome(request, "staff"), "roles": role_rows, "legacy": legacy_rows,
        "superusers": User.objects.filter(is_superuser=True, is_active=True).order_by("username").only("username", "last_login"),
    })


def _log_user(request, person, message):
    model_admin = admin.site._registry.get(type(person))
    if model_admin is not None:
        try:
            model_admin.log_change(request, person, message)
        except Exception:  # the history entry must never undo work that already succeeded
            pass


# ── edit ────────────────────────────────────────────────────────────────

@staff_required
def section_edit(request, key, pk):
    from django.contrib import messages
    from django.forms import modelform_factory
    from django.shortcuts import get_object_or_404

    section = _section(request, key)
    Model = section.get_model()
    change_perm = section.perm.replace(".view_", ".change_")
    if not section.edit or not request.user.has_perm(change_perm):
        raise Http404
    obj = get_object_or_404(Model._default_manager.all(), pk=pk)
    Form = modelform_factory(Model, fields=section.edit)
    form = Form(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        if form.has_changed():
            form.save()
            _log_user(request, obj, "Control: changed " + ", ".join(form.fields[f].label for f in form.changed_data))
            messages.success(request, "Saved.")
        return redirect("control:section_detail", key, pk)
    for field in form.fields.values():
        is_box = getattr(field.widget, "input_type", "") == "checkbox"
        field.widget.attrs.setdefault("class", "sc-check-input" if is_box else "sc-input")
    return render(request, "staffconsole/section_edit.html", {
        **_chrome(request, key), "section": section, "obj": obj, "title": resolve(obj, section.title_path), "form": form,
    })


# ── search everything ───────────────────────────────────────────────────

@staff_required
def search(request):
    from functools import reduce
    from operator import or_

    q = request.GET.get("q", "").strip()[:80]
    groups = []
    if len(q) >= 2:
        for section in SECTIONS:
            if not section.search or not request.user.has_perm(section.perm):
                continue
            qs = section.get_model()._default_manager.all()
            if section.related:
                qs = qs.select_related(*section.related)
            hits = list(qs.filter(reduce(or_, (Q(**{f"{f}__icontains": q}) for f in section.search))).order_by(*section.order)[:5])
            if hits:
                groups.append({"section": section, "rows": [
                    {"url": reverse("control:section_detail", args=[section.key, o.pk]),
                     "cells": [{"label": c.label, **_cell(o, c)} for c in section.columns[:3]]} for o in hits]})
    return render(request, "staffconsole/search.html", {**_chrome(request, "search"), "q": q, "groups": groups})



# ── two-step sign-in ─────────────────────────────────────────────────────

def _safe_next(value):
    return value if value and (value.startswith("/control/") or value.startswith("/admin/")) and "//" not in value[1:] else reverse("control:overview")


def _too_many_tries(user):
    from django.core.cache import cache
    key = f"control:2fa:tries:{user.pk}"
    tries = cache.get(key, 0) + 1
    cache.set(key, tries, 300)
    return tries > 5


@staff_only
def two_factor(request):
    """Set up two-step sign-in the first time (app or email); afterwards, ask for a code once per session."""
    from django.contrib import messages
    from django.core.cache import cache

    nxt = _safe_next(request.GET.get("next") or request.POST.get("next"))
    record = StaffTwoFactor.objects.filter(user=request.user).select_related("user").first()
    if record is None:
        record = StaffTwoFactor.objects.create(user=request.user, secret=twofactor.new_secret())
    setting_up = record.confirmed_at is None
    error, notice = "", ""

    if request.method == "POST" and request.POST.get("send_email"):
        error = twofactor.send_email_code(record)
        notice = "" if error else f"We sent a 6-digit code to {twofactor.masked(request.user.email)}. It works for {twofactor.EMAIL_MINUTES} minutes."
    elif request.method == "POST":
        if _too_many_tries(request.user):
            error = "Too many tries. Wait five minutes, then try again."
        else:
            code = request.POST.get("code", "").strip()
            step = twofactor.matching_step(record.secret, code, after=record.last_step)
            by_email = step is None and twofactor.use_email_code(record, code)
            used_recovery = not setting_up and step is None and not by_email and twofactor.use_recovery_code(record, code)
            if step is not None or by_email or used_recovery:
                cache.delete(f"control:2fa:tries:{request.user.pk}")
                fields, codes = [], None
                if step is not None:
                    record.last_step = step
                    fields.append("last_step")
                if setting_up:
                    codes, record.recovery_codes = twofactor.new_recovery_codes()
                    record.confirmed_at = timezone.now()
                    record.method = "email" if by_email else "app"
                    fields += ["recovery_codes", "confirmed_at", "method"]
                if fields:
                    record.save(update_fields=fields)
                request.session.cycle_key()
                request.session[twofactor.SESSION_KEY] = request.user.pk
                _log_user(request, request.user, "Control: two-step sign-in set up" if setting_up else "Control: signed in with two-step code")
                if codes:
                    return render(request, "staffconsole/two_factor.html", {"mode": "codes", "codes": codes, "next": nxt})
                if used_recovery:
                    messages.warning(request, f"You used a recovery code. {len(record.recovery_codes)} left. Make new ones on Your security.")
                return redirect(nxt)
            error = "That code did not match or has expired. Use the newest code." if not used_recovery else ""

    email_first = not setting_up and record.method == "email"
    context = {"mode": "setup" if setting_up else "verify", "next": nxt, "error": error, "notice": notice,
               "email_first": email_first, "email_to": twofactor.masked(request.user.email),
               "email_pending": bool(record.email_code)}
    if setting_up:
        context["qr"] = twofactor.qr_svg(twofactor.setup_uri(record.secret, request.user.username))
        context["secret"] = " ".join(record.secret[i:i + 4] for i in range(0, len(record.secret), 4))
    return render(request, "staffconsole/two_factor.html", context)


@staff_required
def security(request):
    """Your own two-step sign-in: status and new recovery codes."""
    record = StaffTwoFactor.objects.filter(user=request.user, confirmed_at__isnull=False).select_related("user").first()
    codes, error, notice = None, "", ""
    if request.method == "POST" and record and request.POST.get("send_email"):
        error = twofactor.send_email_code(record)
        notice = "" if error else f"We sent a code to {twofactor.masked(request.user.email)}."
    elif request.method == "POST" and record:
        if _too_many_tries(request.user):
            error = "Too many tries. Wait five minutes, then try again."
        else:
            code = request.POST.get("code", "")
            step = twofactor.matching_step(record.secret, code, after=record.last_step)
            if step is None and not twofactor.use_email_code(record, code):
                error = "That code did not match or has expired. Use the newest code."
            else:
                codes, record.recovery_codes = twofactor.new_recovery_codes()
                record.last_step = step or record.last_step
                record.save(update_fields=["recovery_codes", "last_step"])
                _log_user(request, request.user, "Control: made new recovery codes")
    return render(request, "staffconsole/security.html", {
        **_chrome(request, "security"), "record": record, "codes": codes, "error": error, "notice": notice,
        "required": twofactor.required(),
    })
