"""The rebuilt organizer workspace: what each role may open and change, and the settings that must really work."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.games.models import Game
from apps.tournaments.models import (
    Group, GroupStage, GroupStanding, Match, MatchCenterConfig, Registration, StaffRole, Tournament, TournamentStaffAssignment,
)
from apps.tournaments.models.dispute import DisputeRecord
from apps.tournaments.models.result_submission import MatchResultSubmission
from apps.tournaments.services.evidence_flagging import _extracted_p1_p2
from apps.tournaments.services.participant_identity import ParticipantIdentityService

pytestmark = pytest.mark.django_db
User = get_user_model()


def _user(name, **extra):
    return User.objects.create_user(username=name, email=f"{name}@example.com", password=None, **extra)


@pytest.fixture
def organizer():
    return _user("rebuild_org")


@pytest.fixture
def event(organizer):
    game, _ = Game.objects.get_or_create(
        slug="efootball", defaults={"name": "eFootball", "display_name": "eFootball", "short_code": "EFB", "category": "SPORTS"},
    )
    now = timezone.now()
    return Tournament.objects.create(
        name="Rebuild Cup", slug="rebuild-cup", organizer=organizer, game=game, format="group_playoff",
        participation_type="solo", status="live", max_participants=8, min_participants=2,
        registration_start=now - timedelta(days=9), registration_end=now - timedelta(days=2),
        tournament_start=now - timedelta(days=1),
    )


def _client(user):
    client = APIClient()
    client.force_authenticate(user)
    client.force_login(user)
    return client


@pytest.fixture
def api(organizer):
    return _client(organizer)


def _helper(event, organizer, name, **capabilities):
    role = StaffRole.objects.create(name=name, code=name, capabilities={"view_all": True, **capabilities})
    user = _user(name)
    TournamentStaffAssignment.objects.create(tournament=event, user=user, role=role, assigned_by=organizer)
    return _client(user)


URL = "/api/toc/rebuild-cup/"


# ── Settings ────────────────────────────────────────────────────────────


def _group_with_one_result(event):
    one, two = _user("rebuild_p1"), _user("rebuild_p2")
    stage = GroupStage.objects.create(tournament=event, name="Groups", num_groups=1, group_size=2, advancement_count_per_group=1)
    group = Group.objects.create(tournament=event, name="Group A", display_order=1, max_participants=2, advancement_count=1)
    for user in (one, two):
        GroupStanding.objects.create(group=group, user=user, rank=0)
        Registration.objects.create(tournament=event, user=user, status="confirmed")
    Match.objects.create(
        tournament=event, round_number=1, match_number=1, state="completed", participant1_id=one.id, participant2_id=two.id,
        participant1_score=2, participant2_score=1, winner_id=one.id, loser_id=two.id,
        lobby_info={"group_id": group.id, "stage_id": stage.id},
    )
    return one


def test_table_points_are_the_ones_the_organizer_chose(api, event):
    winner = _group_with_one_result(event)
    points = lambda: float(GroupStanding.objects.get(user=winner).points)

    assert api.get(URL + "settings/").json()["play"]["points_win"] == 3
    assert api.put(URL + "settings/", {"points_win": 5}, format="json").status_code == 200
    assert points() == 5  # counted again at once
    assert api.get(URL + "settings/").json()["play"]["points_win"] == 5

    wrong = api.put(URL + "settings/", {"points_win": 0, "points_loss": 1}, format="json")
    assert wrong.status_code == 400 and "points_win" in wrong.json()["error"]["fields"]
    assert points() == 5


def test_format_and_sign_up_type_are_fixed_once_they_are_in_use(api, event):
    assert api.put(URL + "settings/", {"participation_type": "team"}, format="json").status_code == 200
    assert api.put(URL + "settings/", {"participation_type": "solo", "format": "round_robin"}, format="json").status_code == 200
    _group_with_one_result(event)

    answer = api.put(URL + "settings/", {"participation_type": "team", "format": "swiss"}, format="json")
    assert answer.status_code == 400 and set(answer.json()["error"]["fields"]) == {"format", "participation_type"}


def test_a_wrong_value_names_its_field_and_saves_nothing(api, event):
    answer = api.put(URL + "settings/", {"name": "New name", "platform": "toaster", "entry_fee_deltacoin": "abc"}, format="json")
    assert answer.status_code == 400 and set(answer.json()["error"]["fields"]) == {"platform", "entry_fee_deltacoin"}
    event.refresh_from_db()
    assert event.name == "Rebuild Cup"
    assert api.put(URL + "settings/", {"tournament_end": ""}, format="json").status_code == 200


def test_only_ownlobby_staff_can_make_an_event_official(api, event):
    api.put(URL + "settings/", {"is_official": True, "is_featured": True}, format="json")
    event.refresh_from_db()
    assert not event.is_official and not event.is_featured
    _client(_user("rebuild_admin", is_staff=True, is_superuser=True)).put(URL + "settings/", {"is_official": True}, format="json")
    event.refresh_from_db()
    assert event.is_official


def test_a_head_admin_cannot_delete_the_event(event, organizer):
    head = _helper(event, organizer, "rebuild_head", full_access=True)
    assert head.get(URL + "settings/").status_code == 200
    assert head.post(URL + "settings/danger/delete/", {"confirm_slug": event.slug}, format="json").status_code == 403
    assert Tournament.objects.filter(pk=event.pk).exists()


# ── Matches ─────────────────────────────────────────────────────────────


def _match(event, number=1, **fields):
    one, two = _user(f"rebuild_m{number}a"), _user(f"rebuild_m{number}b")
    return Match.objects.create(**{
        "tournament": event, "round_number": 1, "match_number": number, "state": "scheduled", "participant1_id": one.id,
        "participant2_id": two.id, "participant1_name": one.username, "participant2_name": two.username, **fields,
    })


def _sent(match, side, score_for, score_against):
    user_id = match.participant1_id if side == 1 else match.participant2_id
    return MatchResultSubmission.objects.create(
        match=match, submitted_by_user_id=user_id, submitted_by_team_id=user_id, proof_screenshot_url="https://example.com/shot.png",
        raw_result_payload={"side": side, "score_for": score_for, "score_against": score_against},
    )


def _score(api, match, **body):
    return api.post(f"{URL}matches/{match.id}/score/", body, format="json")


def test_the_organizer_can_start_a_match_nobody_checked_in_for(api, event):
    match = _match(event)
    assert api.post(f"{URL}matches/{match.id}/mark-live/").json()["state"] == "live"
    empty = Match.objects.create(tournament=event, round_number=1, match_number=2, state="scheduled")
    assert api.post(f"{URL}matches/{empty.id}/mark-live/").status_code == 400


def test_a_series_is_saved_game_by_game_and_ends_with_the_deciding_one(api, event):
    match = _match(event, best_of=3)
    assert _score(api, match, games=[{"p1": 13, "p2": 7, "map": "Ascent"}]).status_code == 200
    match.refresh_from_db()
    assert (match.state, match.participant1_score, match.participant2_score, match.winner_id) == ("live", 1, 0, None)
    assert match.game_scores == [{"game": 1, "p1": 13, "p2": 7, "winner_slot": 1, "map": "Ascent"}]

    assert _score(api, match, games=[{"p1": 13, "p2": 13}]).status_code == 400
    assert _score(api, match, games=[{"p1": 1, "p2": 0}] * 3).status_code == 400  # decided after two
    assert _score(api, match, games=[{"p1": 13, "p2": 7}, {"p1": 4, "p2": 13}, {"p1": 9, "p2": 13}]).status_code == 200
    match.refresh_from_db()
    assert (match.state, match.participant1_score, match.participant2_score, match.winner_id) == ("completed", 1, 2, match.participant2_id)
    assert _score(api, match, games=[{"p1": 13, "p2": 7}]).status_code == 400  # would leave a finished match undecided


def test_the_official_result_settles_what_the_players_sent(api, event):
    match = _match(event, state="disputed")
    first, second = _sent(match, 1, 3, 1), _sent(match, 2, 2, 1)
    complaint = DisputeRecord.objects.create(submission=second, opened_by_user_id=match.participant2_id, reason_code="score_mismatch", status="open")
    assert _score(api, match, participant1_score=3, participant2_score=1, potm=2).status_code == 200
    for row in (first, second, complaint):
        row.refresh_from_db()
    assert first.status == second.status == "finalized" and complaint.status not in ("open", "under_review")
    # the pick travels back to the page, so saving again does not lose it
    assert api.get(f"{URL}matches/{match.id}/detail/").json()["match"]["lobby_info"]["potm"] == 2


def test_a_match_that_was_started_again_still_opens(api, event):
    match = _match(event, state="live", best_of=3, game_scores=[{"game": 1, "p1": 13, "p2": 7, "winner_slot": 1}],
                   lobby_info={"potm": 1, "football_stats": {"decided_by": "ft"}, "lobby_code": "ABC"})
    _sent(match, 1, 3, 0)
    assert api.post(f"{URL}matches/{match.id}/reset/", {"confirm_reset": True, "confirmation_text": "reset"}, format="json").status_code == 200
    detail = api.get(f"{URL}matches/{match.id}/detail/")
    assert detail.status_code == 200 and not detail.json()["submissions"]
    assert [(row["score_for"], row["score_against"]) for row in detail.json()["archived_submissions"]] == [(3, 0)]
    match.refresh_from_db()
    assert match.game_scores == [] and not {"potm", "football_stats"} & set(match.lobby_info) and match.lobby_info["lobby_code"] == "ABC"
    # nothing was sent for this attempt, so there is nothing to dispute
    assert api.post(f"{URL}matches/{match.id}/verify/", {"action": "dispute", "notes": "x"}, format="json").status_code == 400


def test_match_filters_keep_their_real_numbers(api, event):
    for number, state in enumerate(("scheduled", "scheduled", "live", "disputed", "pending_result"), 1):
        _match(event, number, state=state)
    answer = api.get(URL + "matches/?state=disputed,pending_result").json()
    assert answer["state_counts"] == {"scheduled": 2, "live": 1, "disputed": 1, "pending_result": 1}
    assert {row["state"] for row in answer["matches"]} == {"disputed", "pending_result"}


def test_a_zero_read_from_a_screenshot_is_a_score():
    assert _extracted_p1_p2({"participant1_score": 0, "participant2_score": 3}) == (0, 3)
    assert _extracted_p1_p2({"home_score": 2, "away_score": 0}) == (2, 0)
    assert _extracted_p1_p2({}) == (None, None)


# ── Roles ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("path, capability", [
    ("announcements/", "make_announcements"), ("streams/assign/", "manage_media"), ("staff/", "manage_staff"),
    ("settings/map-pool/", "edit_settings"), ("rosters/config/", "manage_registrations"), ("prizes/save/", "edit_settings"),
])
def test_the_server_refuses_what_a_role_may_not_change(event, organizer, path, capability):
    assert _helper(event, organizer, "rebuild_viewer").post(URL + path, {}, format="json").status_code == 403
    assert _helper(event, organizer, "rebuild_allowed", **{capability: True}).post(URL + path, {}, format="json").status_code != 403


def test_a_helper_only_gets_links_to_screens_the_role_can_open(event, organizer):
    page = _helper(event, organizer, "rebuild_scorer", manage_brackets=True).get("/toc/rebuild-cup/").content.decode()
    style = next(part.split("</style>", 1)[0] for part in page.split("<style") if "[data-cap-require" in part)
    assert '[href="#payments"]' in style and '[href="#matches"]' not in style


def test_match_staff_can_open_the_match_room(event, organizer):
    from apps.tournaments.views.match_room import _resolve_match_room_access

    match = _match(event, state="live")
    _helper(event, organizer, "rebuild_ref", can_referee_matches=True)
    _helper(event, organizer, "rebuild_look")
    access = {name: _resolve_match_room_access(User.objects.get(username=name), match) for name in ("rebuild_ref", "rebuild_look")}
    assert access["rebuild_ref"]["is_staff"] and not access["rebuild_look"]["allowed"]


def test_adding_a_paused_helper_again_switches_them_back_on(api, event, organizer):
    _helper(event, organizer, "rebuild_paused")
    helper = TournamentStaffAssignment.objects.get(tournament=event, user__username="rebuild_paused")
    TournamentStaffAssignment.objects.filter(pk=helper.pk).update(is_active=False)
    assert api.post(f"{URL}staff/", {"user_id": helper.user_id, "role_id": helper.role_id}, format="json").status_code in (200, 201)
    helper.refresh_from_db()
    assert helper.is_active


def test_bad_numbers_get_a_clear_message(api, event):
    for body in ({"min_roster_size": 5, "max_roster_size": 2}, {"max_roster_size": "many"}, {"max_subs": -1}):
        response = api.post(f"{URL}rosters/config/", body, format="json")
        assert response.status_code == 400 and response.json()["error"]
    event.refresh_from_db()
    assert "rosters" not in (event.config or {})
    assert api.post(f"{URL}rosters/config/", {"min_roster_size": 5, "max_roster_size": 7, "max_subs": 2}, format="json").status_code == 200
    assert api.post(f"{URL}prizes/placements/assign/", {"rank": "first", "recipient_id": 1}, format="json").status_code == 400


def test_staff_can_open_a_dispute_on_a_sent_result(api, event):
    match = _match(event, state="pending_result")
    sent = _sent(match, 1, 3, 1)
    body = {"action": "dispute", "reason_code": "score_mismatch", "notes": "Different screenshots"}
    assert api.post(f"{URL}matches/{match.id}/verify/", body, format="json").status_code == 200
    match.refresh_from_db()
    assert match.state == "disputed" and sent.disputes.get().description == "Different screenshots"


def test_sent_scores_are_compared_side_by_side_for_each_game(event):
    from types import SimpleNamespace

    from apps.tournaments.api.toc.matches_service import TOCMatchesService

    match = _match(event, state="live")

    def verdict(*rows):
        sent = [SimpleNamespace(status="pending", game_number=game, submitted_by_team_id=side, submitted_by_user_id=side,
                                raw_result_payload=dict(zip(("score_p1", "score_p2"), score))) for game, side, score in rows]
        return TOCMatchesService._compute_verification_status(match, sent)["code"]

    assert verdict((1, 7, (3, 1)), (2, 7, (0, 2))) == "pending"  # two games from one side
    assert verdict((1, 7, (3, 1)), (1, 8, (3, 1)), (2, 7, (0, 2)), (2, 8, (0, 2))) == "match"
    assert verdict((1, 7, (3, 1)), (1, 8, (3, 1)), (2, 7, (0, 2)), (2, 8, (2, 0))) == "mismatch"
    assert verdict((None, 7, ()), (None, 8, ())) == "pending"  # no readable score is not agreement


# ── Names, streams and pages ────────────────────────────────────────────


def test_a_battle_royale_lobby_has_a_name_instead_of_two_sides(api, event):
    lobby = Match.objects.create(tournament=event, round_number=1, match_number=1, state="scheduled", scheduled_time=timezone.now(),
                                 lobby_info={"br_session": True, "session_number": 2})
    assert ParticipantIdentityService.sides(lobby, {}) == ("Lobby 2", "")
    calendar = api.get(f"{URL}schedule/export.ics").content.decode()
    assert "SUMMARY:Lobby 2" in calendar and " vs " not in calendar


def test_a_new_stream_replaces_the_old_link_of_that_match(api, event):
    match = _match(event)
    page = MatchCenterConfig.objects.create(tournament=event, match_overrides={str(match.id): {"stream_url": "https://youtu.be/old", "theme": "x"}})
    body = {"match_id": match.id, "stream_url": "https://youtu.be/new"}
    assert api.post(f"{URL}streams/assign/", body, format="json").status_code == 200
    page.refresh_from_db()
    assert page.match_overrides == {str(match.id): {"theme": "x"}}


def test_the_registration_form_carries_its_own_token(api, event):
    """The cookie cannot be read by scripts in production, so the page must not depend on it."""
    form = api.get("/toc/rebuild-cup/form-configuration/").content.decode().split('id="reg-form"', 1)[1].split("</form>", 1)[0]
    assert 'name="csrfmiddlewaretoken"' in form


def test_a_live_event_cannot_be_archived(api, event):
    refused = api.post(URL + "settings/danger/archive/")
    event.refresh_from_db()
    assert refused.status_code == 400 and event.status == Tournament.LIVE

    Tournament.objects.filter(pk=event.pk).update(status=Tournament.CANCELLED)
    assert api.post(URL + "settings/danger/archive/").status_code == 200
    event.refresh_from_db()
    assert event.status == Tournament.ARCHIVED
