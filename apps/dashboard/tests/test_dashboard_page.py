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
        participation_type="SOLO", max_participants=2, min_participants=2, registration_start=now, registration_end=now, tournament_start=now,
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
