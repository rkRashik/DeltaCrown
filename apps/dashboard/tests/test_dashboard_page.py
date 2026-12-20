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
