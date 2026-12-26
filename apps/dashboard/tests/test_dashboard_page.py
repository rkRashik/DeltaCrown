import pytest
from django.urls import reverse
from django.utils import timezone

from apps.dashboard.views import _up_next
from apps.organizations.tests.factories import UserFactory


def test_up_next_prefers_the_nearest_match_and_opens_the_room_only_when_it_is_open():
    soon = timezone.now()
    nm = {"match_id": 5, "tournament_name": "Cup", "tournament_slug": "cup", "opponent_name": "Rivals", "scheduled_time": soon,
          "state": "scheduled", "match_room_url": "/tournaments/cup/matches/5/room/", "game_icon": None}
    closed = _up_next(nm, None)
    assert closed["room_open"] is False and closed["hub_url"] == "/tournaments/cup/hub/" and closed["game_icon"] == ""
    # The same match turning up as the imminent lobby opens the room.
    assert _up_next(nm, {**nm, "lobby_open": True})["room_open"] is True
    assert _up_next({**nm, "state": "live"}, None)["is_live"] is True
    # A different imminent lobby never changes the lead match.
    assert _up_next(nm, {**nm, "match_id": 9, "lobby_open": True})["room_open"] is False
    assert _up_next({**nm, "state": "check_in"}, None)["hint"].startswith("Check-in is open") and closed["hint"].startswith("The room opens")
    assert _up_next(None, None) is None


@pytest.mark.django_db
def test_dashboard_renders_for_a_new_player_and_leads_with_the_checklist(client):
    user = UserFactory()
    client.force_login(user)
    response = client.get(reverse("dashboard:index"))
    assert response.status_code == 200
    html = response.content.decode()
    assert 'id="dashboard"' in html and "Set up your player card" in html
    assert 'db-count' not in html            # no match, so no countdown
    assert "Create a team" in html             # empty squads show one prompt, not an empty box
    assert "command-center" not in html        # the old page is gone
    assert 'id="dbInvites"' not in html and 'id="dbApps"' not in html


@pytest.mark.django_db
def test_dashboard_requires_sign_in(client):
    assert client.get(reverse("dashboard:index")).status_code == 302


@pytest.mark.django_db
def test_week_schedule_lists_a_solo_players_own_match_and_skips_cancelled_ones():
    import uuid
    from datetime import timedelta

    from apps.dashboard.secondary_data import _load_week_schedule
    from apps.organizations.tests.factories import GameFactory
    from apps.tournaments.models import Match, Tournament

    user, organizer, game = UserFactory(), UserFactory(), GameFactory(short_code="WK1")
    now = timezone.now()
    tournament = Tournament.objects.create(
        name="Solo Cup", slug=f"solo-{uuid.uuid4().hex[:8]}", game=game, organizer=organizer, format=Tournament.SINGLE_ELIMINATION,
        participation_type=Tournament.SOLO, max_participants=2, min_participants=2, registration_start=now, registration_end=now, tournament_start=now,
    )
    soon = now + timedelta(days=1)
    for n, state in enumerate((Match.SCHEDULED, Match.CANCELLED), start=1):
        Match.objects.create(tournament=tournament, round_number=1, match_number=n, participant1_id=user.id, participant1_name="Me",
                             participant2_id=999000 + n, participant2_name=f"Rival {n}", state=state, scheduled_time=soon)
    week = _load_week_schedule(user, [], now)["week_schedule"]
    assert len(week) == 7 and week[0]["is_today"]
    events = [e for day in week for e in day["events"]]
    assert [e["title"] for e in events] == ["Rival 1"]
    assert events[0]["url"] == f"/tournaments/{tournament.slug}/hub/" and events[0]["where"] == "Solo Cup"
    # Shifting by a week moves the window; nothing is scheduled there.
    assert not [e for day in _load_week_schedule(user, [], now, week_offset=1)["week_schedule"] for e in day["events"]]


def _tournament(game, organizer, status="live", **extra):
    import uuid
    from apps.tournaments.models import Tournament
    now = timezone.now()
    return Tournament.objects.create(
        name="Desk Cup", slug=f"desk-{uuid.uuid4().hex[:8]}", game=game, organizer=organizer, format=Tournament.SINGLE_ELIMINATION,
        participation_type=Tournament.SOLO, max_participants=4, min_participants=2, registration_start=now, registration_end=now, tournament_start=now,
        status=status, **extra,
    )


@pytest.mark.django_db
def test_form_guide_reports_the_last_results_newest_first_with_totals():
    from datetime import timedelta
    from apps.dashboard.secondary_data import _load_form
    from apps.organizations.tests.factories import GameFactory
    from apps.tournaments.models import Match

    user, rival = UserFactory(), UserFactory()
    t = _tournament(GameFactory(short_code="FRM"), rival)
    base = timezone.now() - timedelta(days=9)
    # oldest to newest: win, loss, draw, win
    for n, winner in enumerate((user.id, 4242, None, user.id), start=1):
        loser = None if winner is None else (4242 if winner == user.id else user.id)
        Match.objects.create(tournament=t, round_number=1, match_number=n, participant1_id=user.id, participant2_id=4242, winner_id=winner,
                             loser_id=loser, state=Match.COMPLETED, scheduled_time=base + timedelta(days=n))
    out = _load_form(user, [])
    assert out["form"] == ["W", "D", "L", "W"]
    assert out["tm_stats"] == {"wins": 2, "losses": 1, "draws": 1, "total": 4, "win_rate": 50}


@pytest.mark.django_db
def test_organizer_desk_counts_what_waits_per_event_and_ignores_finished_events():
    from apps.dashboard.secondary_data import _load_organizer_desk
    from apps.organizations.tests.factories import GameFactory
    from apps.tournaments.models import Match

    organizer, game = UserFactory(), GameFactory(short_code="DSK")
    live = _tournament(game, organizer, "live")
    _tournament(game, organizer, "completed")
    Match.objects.create(tournament=live, round_number=1, match_number=1, participant1_id=1, participant2_id=2, state=Match.PENDING_RESULT)
    desk = _load_organizer_desk(organizer)["organizer_desk"]
    assert [r["slug"] for r in desk["rows"]] == [live.slug] and desk["results"] == 1 and desk["total"] == 1
    assert _load_organizer_desk(UserFactory())["organizer_desk"] is None


@pytest.mark.django_db
def test_pin_team_only_for_your_own_squads(client):
    from apps.organizations.choices import MembershipRole
    from apps.organizations.tests.factories import GameFactory, TeamFactory, TeamMembershipFactory

    user, game = UserFactory(), GameFactory(short_code="PIN")
    mine, theirs = TeamFactory(game_id=game.id), TeamFactory(game_id=game.id)
    TeamMembershipFactory(team=mine, user=user, role=MembershipRole.PLAYER)
    client.force_login(user)
    url = reverse("dashboard:pin_team")
    assert client.get(url).status_code == 405
    assert client.post(url, {"team_id": theirs.id}).status_code == 403
    assert client.post(url, {"team_id": "x"}).status_code == 400
    assert client.post(url, {"team_id": mine.id}).json() == {"ok": True}
    user.profile.refresh_from_db()
    assert user.profile.primary_team_id == mine.id


def test_overdue_scheduled_match_is_flagged_and_hints_at_rescheduling():
    from datetime import timedelta
    nm = {"match_id": 5, "tournament_name": "Cup", "tournament_slug": "cup", "opponent_name": "R", "state": "scheduled",
          "scheduled_time": timezone.now() - timedelta(hours=5)}
    out = _up_next(nm, None)
    assert out["overdue"] is True and "reschedule" in out["hint"]
