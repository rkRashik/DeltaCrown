"""How many players a team may bring: the game's sizes, the organizer's own numbers, and who sits out."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.games.models import Game, GameRosterConfig
from apps.organizations.models import Team, TeamMembership
from apps.tournaments.models import Registration, Tournament
from apps.tournaments.models.form_configuration import TournamentFormConfiguration
from apps.tournaments.models.hosting_config import TournamentHostingConfig
from apps.tournaments.services.eligibility_service import RegistrationEligibilityService
from apps.tournaments.services.lineup_limits import lineup_limits, lineup_problem
from apps.user_profile.models import GameProfile, UserProfile

pytestmark = pytest.mark.django_db
User = get_user_model()


@pytest.fixture
def squad_game():
    game, _ = Game.objects.get_or_create(
        slug="freefire", defaults={"name": "Free Fire", "display_name": "Free Fire", "short_code": "FF", "category": "BR"},
    )
    GameRosterConfig.objects.update_or_create(game=game, defaults={
        "min_team_size": 4, "max_team_size": 4, "min_substitutes": 0, "max_substitutes": 4, "min_roster_size": 4, "max_roster_size": 8,
    })
    return Game.objects.get(pk=game.pk)


def _team(game, size):
    players = []
    for number in range(size):
        user = User.objects.create_user(username=f"squad_{number}", email=f"squad_{number}@example.com", password=None)
        UserProfile.objects.get_or_create(user=user)
        GameProfile.objects.create(user=user, game=game, ign=f"Squad {number}", in_game_name=f"Squad {number}")
        players.append(user)
    team = Team.objects.create(name="Squad", slug="squad", game_id=game.id, created_by=players[0], status="ACTIVE")
    members = [
        TeamMembership.objects.create(
            team=team, user=user, status="ACTIVE", role="PLAYER" if number else "OWNER",
            roster_slot="STARTER" if number < 4 else "SUBSTITUTE",
        ) for number, user in enumerate(players)
    ]
    return players[0], team, members


def _event(game, **config):
    now = timezone.now()
    return Tournament.objects.create(
        name="Squad Cup", slug="squad-cup", game=game, format="battle_royale", participation_type="team",
        organizer=User.objects.create_user(username="squad_org", email="squad_org@example.com", password=None),
        status="registration_open", max_participants=12, min_participants=2, config={"rosters": config} if config else {},
        registration_start=now - timedelta(days=1), registration_end=now + timedelta(days=1), tournament_start=now + timedelta(days=2),
    )


def test_a_squad_of_four_may_enter_a_squad_game(squad_game):
    captain, _, _ = _team(squad_game, 4)
    event = _event(squad_game)
    assert RegistrationEligibilityService.check_eligibility(event, captain)["can_register"]
    assert RegistrationEligibilityService.check_eligibility_bulk([event], captain)[event.id]["can_register"]


def test_the_organizers_numbers_win_over_the_game(squad_game):
    event = _event(squad_game, min_roster_size=3, max_roster_size=5, max_subs=1)
    limits = lineup_limits(event)
    assert (limits["min_team_size"], limits["min_players"], limits["max_roster_size"], limits["max_substitutes"]) == (3, 3, 5, 1)
    assert not lineup_problem(event, 3, 0) and not lineup_problem(event, 4, 1)
    assert "starters" in lineup_problem(event, 2, 2)
    assert "starters" in lineup_problem(event, 5, 0)
    assert "allows 5 players" in lineup_problem(event, 4, 2)


def test_a_captain_of_a_big_team_leaves_players_out(client, squad_game):
    captain, team, members = _team(squad_game, 6)
    event = _event(squad_game, min_roster_size=4, max_roster_size=5, max_subs=1)
    client.force_login(captain)
    url = reverse("tournaments:register", kwargs={"slug": event.slug})
    form = {"terms_agreed": "1", "full_name": "Captain", "email": captain.email, "team_id": team.id, "game_id": "Squad 0", "phone": "01700000000", "discord": "squad"}

    page = client.get(url)
    assert page.context["fields"]["game_id"]["value"] == "Squad 0", "the captain's saved game ID is used"
    client.post(url, form)
    assert not Registration.objects.filter(tournament=event).exists()

    client.post(url, {**form, f"member_{members[5].id}_roster_slot": "NOT_PLAYING"})
    entry = Registration.objects.get(tournament=event)
    lineup = entry.lineup_snapshot
    assert mail.outbox and all(len(m.to) == 1 and "Sign-up received" in m.subject for m in mail.outbox), "one private email each"
    sent = client.get(reverse("tournaments:dynamic_registration_success", kwargs={"tournament_slug": event.slug, "registration_id": entry.id})).content.decode()
    assert "Waiting for approval" in sent and "confirmed" not in sent.split("</title>")[0], "an entry the organizer has not approved"
    assert {entry["username"] for entry in lineup} == {f"squad_{number}" for number in range(5)}


def test_an_uploaded_logo_is_kept_and_organizers_get_real_ids(client, squad_game, settings, tmp_path):
    from io import BytesIO
    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image
    settings.MEDIA_ROOT = tmp_path
    captain, team, _ = _team(squad_game, 4)
    GameProfile.objects.filter(user=captain, game=squad_game).update(metadata={"ign": "Squad 0", "player_id": "512345678"})
    event = _event(squad_game)
    config = TournamentFormConfiguration.get_or_create_for_tournament(event)
    config.enable_team_logo_upload = True
    config.save()
    client.force_login(captain)
    url = reverse("tournaments:register", kwargs={"slug": event.slug})
    page = client.get(url)
    assert page.context["form_config"]["enable_team_logo_upload"] and page.context["fields"]["game_id"]["value"] == "512345678"
    picture = BytesIO()
    Image.new("RGB", (8, 8)).save(picture, "PNG")
    client.post(url, {
        "terms_agreed": "1", "full_name": "Captain", "email": captain.email, "team_id": team.id, "phone": "01700000000", "discord": "squad",
        "team_logo": SimpleUploadedFile("logo.png", picture.getvalue(), "image/png"),
    })
    entry = Registration.objects.get(tournament=event)
    assert {row["game_id"] for row in entry.lineup_snapshot} == {"512345678", "Squad 1", "Squad 2", "Squad 3"}
    team.refresh_from_db()
    assert team.logo


def test_the_wizard_saves_the_lineup_and_the_server(squad_game):
    host = User.objects.create_user(username="squad_host", email="squad_host@example.com", password=None, is_staff=True)
    api, now = APIClient(), timezone.now()
    api.force_authenticate(host)
    TournamentHostingConfig.objects.update_or_create(pk=TournamentHostingConfig.get_solo().pk, defaults={"hosting_fee_enabled": False})
    body = {
        "name": "Wizard Cup", "game_id": squad_game.id, "format": "battle_royale", "participation_type": "team", "max_participants": 12,
        "registration_start": now.isoformat(), "registration_end": (now + timedelta(days=1)).isoformat(),
        "tournament_start": (now + timedelta(days=2)).isoformat(), "roster_min": 4, "roster_max": 6, "roster_subs": 2, "server_region": "Singapore",
    }
    assert api.post("/api/tournaments/tournaments/", {**body, "roster_max": 3}, format="json").status_code == 400
    response = api.post("/api/tournaments/tournaments/", body, format="json")
    assert response.status_code == 201, response.content
    event = Tournament.objects.get(name="Wizard Cup")
    assert event.min_participants == 2
    assert event.config["rosters"] == {"min_roster_size": 4, "max_roster_size": 6, "max_subs": 2}
    assert event.match_settings["values"] == {"server_region": "Singapore"}
