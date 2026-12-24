"""TA-12 format matrix: every format's Detail, Hub, TOC, Match Center and Arena pages load after fixtures
are generated and one match is played. Catches a format that breaks a surface nobody opened by hand."""
import traceback
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.test import Client

from apps.games.models import Game
from apps.tournaments.models import Tournament, Registration, Match
from apps.tournaments.services.format_strategy import get_strategy

User = get_user_model()

FORMATS = [
    Tournament.SINGLE_ELIM, Tournament.DOUBLE_ELIM, Tournament.ROUND_ROBIN,
    Tournament.SWISS, Tournament.BATTLE_ROYALE,
]


def _make(fmt, n=8):
    game, _ = Game.objects.get_or_create(slug="efootball", defaults={
        "name": "eFootball", "display_name": "eFootball", "category": "SPORTS", "is_active": True})
    slug = f"mx-{fmt.replace('_', '-')}"
    org = User.objects.create_user(username=f"org_{slug}", email=f"org_{slug}@x.test", password="pw", is_staff=True)
    now = timezone.now()
    t = Tournament.objects.create(
        name=f"Matrix {fmt}", slug=slug, game=game, organizer=org, format=fmt,
        participation_type=Tournament.SOLO, max_participants=16, min_participants=2,
        status=Tournament.LIVE, registration_start=now - timedelta(days=5),
        registration_end=now - timedelta(days=1), tournament_start=now)
    players = []
    for i in range(n):
        u = User.objects.create_user(username=f"p{i}_{slug}", email=f"p{i}_{slug}@x.test", password="pw")
        Registration.objects.create(tournament=t, user=u, status=Registration.CONFIRMED)
        players.append(u)
    return t, org, players


def _complete_first(t):
    m = Match.objects.filter(tournament=t, is_deleted=False, participant1_id__isnull=False,
                             participant2_id__isnull=False).order_by("round_number", "match_number").first()
    if not m:
        return None
    m.state = Match.LIVE
    m.save()
    m.participant1_score, m.participant2_score = 2, 1
    m.winner_id, m.loser_id = m.participant1_id, m.participant2_id
    m.state = Match.COMPLETED
    m.completed_at = timezone.now()
    m.save()
    if m.bracket_id:
        from apps.tournaments.services.bracket_service import BracketService
        BracketService.update_bracket_after_match(m)
    return m


def _hit(client, url):
    try:
        r = client.get(url)
        row = {"url": url, "status": r.status_code}
        if r.status_code in (301, 302):
            row["to"] = r.get("Location")
        return row
    except Exception as exc:
        return {"url": url, "error": f"{type(exc).__name__}: {exc}", "tb": traceback.format_exc()[-1500:]}


@pytest.mark.django_db
@pytest.mark.parametrize("fmt", FORMATS)
def test_every_surface_loads_for_format(fmt):
    t, org, players = _make(fmt)
    get_strategy(fmt).generate_fixtures(t, {})
    assert Match.objects.filter(tournament=t, is_deleted=False).exists()
    # Battle royale lobbies have no fixed sides, so there is no head-to-head match to finish.
    done = _complete_first(t) or Match.objects.filter(tournament=t, is_deleted=False).first()

    s = t.slug
    nxt = Match.objects.filter(tournament=t, is_deleted=False).exclude(pk=done.pk).first()
    anon, player, boss = Client(), Client(), Client()
    player.force_login(players[0])
    boss.force_login(org)
    checks = [(anon, u) for u in (
        f"/tournaments/{s}/", f"/tournaments/{s}/bracket/", f"/tournaments/{s}/leaderboard/",
        f"/tournaments/{s}/groups/standings/", f"/tournaments/{s}/spectate/", "/arena/", "/",
        f"/tournaments/{s}/matches/{done.id}/", f"/tournaments/{s}/matches/{nxt.id}/")]
    checks += [(player, f"/tournaments/{s}/hub/{p}") for p in (
        "", "api/state/", "api/unified/", "api/bracket/", "api/standings/", "api/matches/")]
    checks += [(boss, u) for u in (f"/toc/{s}/",) + tuple(f"/api/toc/{s}/{p}" for p in (
        "overview/", "brackets/", "schedule/", "matches/", "standings/", "groups/", "lobby/"))]
    broken = [row for row in (_hit(c, u) for c, u in checks) if row.get("error") or row["status"] >= 400]
    assert broken == [], broken


@pytest.mark.django_db
def test_double_elim_detail_shows_the_whole_tree():
    """TA-14: rounds with no match yet still show on the Detail Bracket tab, each in its lane."""
    t, org, players = _make(Tournament.DOUBLE_ELIM)
    get_strategy(Tournament.DOUBLE_ELIM).generate_fixtures(t, {})
    _complete_first(t)
    dx = Client().get(f"/tournaments/{t.slug}/").context["dx"]
    lanes = {sec["key"]: [r["title"] for r in sec["rounds"]] for sec in dx["bracket"]}
    assert lanes["winners"][-1] == "WB Final"
    assert lanes["losers"][-1] == "LB Final"
    assert lanes["grand_final"] == ["Grand Final"]


@pytest.mark.django_db
def test_battle_royale_format_uses_the_lobby_layout_on_any_game():
    """TA-15: a battle royale event on a 1v1 game still gets the lobby layout, not a 1v1 one."""
    t, org, players = _make(Tournament.BATTLE_ROYALE)
    get_strategy(Tournament.BATTLE_ROYALE).generate_fixtures(t, {})
    dx = Client().get(f"/tournaments/{t.slug}/").context["dx"]
    assert dx["road"] and all(seg["label"].startswith("Day ") for seg in dx["road"]), dx["road"]
