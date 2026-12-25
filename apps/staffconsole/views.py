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

from .models import DailyVisit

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


TOOLS = [
    # (group, label, icon, url name, permission needed)
    ("Events", "Tournaments", "trophy", "admin:tournaments_tournament_changelist", "tournaments.view_tournament"),
    ("Events", "Registrations", "user-check", "admin:tournaments_registration_changelist", "tournaments.view_registration"),
    ("Events", "Matches", "sword", "admin:tournaments_match_changelist", "tournaments.view_match"),
    ("Events", "Add a player", "user-plus", "admin_add_player", "tournaments.add_registration"),
    ("Money", "Payment checks", "receipt", "admin:tournaments_paymentverification_changelist", "tournaments.view_paymentverification"),
    ("Money", "Withdrawals", "hand-coins", "admin:economy_withdrawalrequest_changelist", "economy.view_withdrawalrequest"),
    ("People", "Users", "user", "admin:accounts_user_changelist", "accounts.view_user"),
    ("People", "Teams", "users-three", "admin:organizations_team_changelist", "organizations.view_team"),
    ("People", "Organizations", "buildings", "admin:organizations_organization_changelist", "organizations.view_organization"),
    ("People", "Game passports", "identification-card", "game_passport_admin:dashboard", "user_profile.view_gameprofile"),
    ("Safety", "Reports", "flag", "admin:moderation_abusereport_changelist", "moderation.view_abusereport"),
    ("Safety", "Disputes", "gavel", "admin:tournaments_disputerecord_changelist", "tournaments.view_disputerecord"),
    ("Safety", "Sanctions", "prohibit", "admin:moderation_moderationsanction_changelist", "moderation.view_moderationsanction"),
]


def nav_groups(user):
    """Menu for this person: only the tools their role may open."""
    groups = {}
    for group, label, icon, name, perm in TOOLS:
        url = _link(name) if user.has_perm(perm) else ""
        if url:
            groups.setdefault(group, []).append({"label": label, "icon": icon, "url": url})
    return list(groups.items())


def staff_required(view):
    """Signed-out people go to the site sign-in; signed-in people who are not staff get a plain 404."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse("account:login"))
        if not (request.user.is_active and request.user.is_staff):
            raise Http404
        return view(request, *args, **kwargs)
    return wrapped


@staff_required
def admin_entry(request):
    """/admin/ is the one door: Control for everyone on staff; ?db=1 opens the Database home."""
    if request.GET.get("db") is not None:
        return admin.site.admin_view(admin.site.index)(request)
    return redirect("control:overview")


def admin_login(request):
    """Django admin sign-in goes through the site sign-in, which is rate limited."""
    if request.user.is_authenticated and not request.user.is_staff:
        raise Http404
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
        "nav": nav_groups(request.user),
        "can_open_database": request.user.is_superuser or bool(admin.site.get_app_list(request)),
        "create_url": _link("tournaments:create"),
    }
    return render(request, "staffconsole/overview.html", context)
