"""Staff console: one calm overview of what needs a person today, plus a real-visitor counter."""
import hashlib
import re
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import render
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
    # (group, label, icon, url name, query)
    ("Events", "Tournaments", "trophy", "admin:tournaments_tournament_changelist", ""),
    ("Events", "Registrations", "user-check", "admin:tournaments_registration_changelist", ""),
    ("Events", "Matches", "sword", "admin:tournaments_match_changelist", ""),
    ("Events", "Add a player", "user-plus", "admin_add_player", ""),
    ("Money", "Payment checks", "receipt", "admin:tournaments_paymentverification_changelist", ""),
    ("Money", "Withdrawals", "hand-coins", "admin:economy_withdrawalrequest_changelist", ""),
    ("People", "Users", "user", "admin:accounts_user_changelist", ""),
    ("People", "Teams", "users-three", "admin:organizations_team_changelist", ""),
    ("People", "Organizations", "buildings", "admin:organizations_organization_changelist", ""),
    ("People", "Game passports", "identification-card", "game_passport_admin:dashboard", ""),
    ("Safety", "Reports", "flag", "admin:moderation_abusereport_changelist", ""),
    ("Safety", "Disputes", "gavel", "admin:tournaments_disputerecord_changelist", ""),
    ("Safety", "Sanctions", "prohibit", "admin:moderation_moderationsanction_changelist", ""),
]


def nav_groups():
    groups = {}
    for group, label, icon, name, query in TOOLS:
        url = _link(name, query)
        if url:
            groups.setdefault(group, []).append({"label": label, "icon": icon, "url": url})
    return list(groups.items())


@staff_member_required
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
        "needs": _needs_action(pending_regs),
        "visitors": _visitors(today),
        "live": live,
        "upcoming": upcoming,
        "matches": matches,
        "new_users": new_users,
        "recent_users": User.objects.order_by("-date_joined").only("username", "date_joined")[:6],
        "nav": nav_groups(),
        "create_url": _link("tournaments:create"),
    }
    return render(request, "staffconsole/overview.html", context)
