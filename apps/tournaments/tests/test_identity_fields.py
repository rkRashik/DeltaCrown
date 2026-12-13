"""eFootball identity defaults, organizer field settings and the writers that must respect them."""
import importlib

import pytest
from django.apps import apps as django_apps
from django.core.exceptions import ValidationError

from apps.games.models import GamePlayerIdentityConfig
from apps.tournaments.api.toc.settings_service import TOCSettingsService
from apps.tournaments.models import Match, Registration, Tournament, TournamentFormConfiguration
from apps.tournaments.services import passport_policy
from apps.tournaments.services import quick_join_service as qj
from apps.tournaments.tests.test_quick_join import _game, _tournament
from apps.user_profile.models import GameProfile
from apps.user_profile.services.passport_validator import validate_passport_payload

pytestmark = pytest.mark.django_db
USER_ID = 'ABCD-123-456-789'


def _player(django_user_model, name):
    return django_user_model.objects.create_user(username=name, email=f'{name}@example.com')


@pytest.fixture
def cup(django_user_model):
    """A free solo eFootball event on the schema as it is in production before this change, then migrated."""
    game = _game(slug='efootball', konami_required=True)
    GamePlayerIdentityConfig.objects.create(game=game, field_name='team_name', display_name='Team Name',
                                            is_required=False, max_length=32, order=5)
    migration = importlib.import_module('apps.games.migrations.0015_efootball_casual_identity_defaults')
    migration.apply(django_apps, None)
    tournament = _tournament(game, _player(django_user_model, 'org'), slug='id-cup')
    return tournament


def _join(tournament, user, values, messenger=''):
    from apps.tournaments.models.join_link import TournamentJoinLink
    link, _ = TournamentJoinLink.objects.get_or_create(tournament=tournament, label='t',
                                                       defaults={'created_by': tournament.organizer})
    return qj.join(link, user, values, messenger)[0]


def _optional_passport(tournament):
    Tournament.objects.filter(pk=tournament.pk).update(config={'require_game_passport': False})
    tournament.refresh_from_db()


def _asked(tournament):
    return {f.name: f.required for f in qj.identity_fields(tournament.game, None, tournament)}


def test_only_the_user_id_is_required_and_konami_id_is_not_asked(cup):
    assert _asked(cup) == {'user_id': True, 'username': False, 'team_name': False}


@pytest.mark.parametrize('passport_optional', [False, True])
def test_the_user_id_alone_registers_without_publishing_it(cup, django_user_model, passport_optional):
    if passport_optional:
        _optional_passport(cup)
    user = django_user_model.objects.create_user(username='someone_9', email='someone@example.com', password=None)
    registration = _join(cup, user, {'user_id': USER_ID})
    user.refresh_from_db()
    assert registration.registration_data['game_id'] == USER_ID
    assert USER_ID not in (user.username, registration.registration_data['ign'])
    assert user.username.startswith('player')  # not the email-derived name either
    passport = GameProfile.objects.filter(user=user).first()
    assert (passport is None) == passport_optional
    if passport:
        assert USER_ID not in (passport.ign, passport.in_game_name)


def test_an_organizer_can_require_an_optional_field_until_registration_starts(cup, django_user_model):
    Tournament.objects.filter(pk=cup.pk).update(status='published')
    cup.refresh_from_db()
    saved = TOCSettingsService.update_form_configuration(
        cup, {'identity_field_states': {'team_name': 'required', 'username': 'hidden', 'messenger': 'required'}})
    assert 'error' not in saved
    cup.refresh_from_db()
    assert _asked(cup) == {'user_id': True, 'team_name': True}
    for locked in ({'user_id': 'optional'}, {'nonsense': 'hidden'}):
        assert 'error' in TOCSettingsService.update_form_configuration(cup, {'identity_field_states': locked})

    Tournament.objects.filter(pk=cup.pk).update(status='registration_open')
    cup.refresh_from_db()
    user = _player(django_user_model, 'p1')
    for values, messenger in (({'user_id': USER_ID}, 'm'), ({'user_id': USER_ID, 'team_name': 'FC'}, '')):
        with pytest.raises(qj.QuickJoinError):
            _join(cup, user, values, messenger)
    _join(cup, user, {'user_id': USER_ID, 'team_name': 'FC'}, 'Me')
    assert 'error' in TOCSettingsService.update_form_configuration(cup, {'identity_field_states': {'team_name': 'hidden'}})


def test_a_route_that_collects_no_fields_refuses_when_the_organizer_requires_one(cup, django_user_model):
    user = _player(django_user_model, 'p2')
    GameProfile.objects.create(user=user, game=cup.game, ign='p2', metadata={'user_id': USER_ID})
    passport_policy.require_passport(cup, user)
    cup.config = {qj.STATES_KEY: {'team_name': 'required'}}
    with pytest.raises(ValidationError):
        passport_policy.require_passport(cup, user)


@pytest.mark.parametrize('passport_optional', [False, True])
def test_one_user_id_cannot_be_claimed_by_a_second_account(cup, django_user_model, passport_optional):
    owner = _player(django_user_model, 'owner')
    # An older Passport keyed by KONAMI ID still protects its User ID.
    GameProfile.objects.create(user=owner, game=cup.game, ign='owner', identity_key='oldkonami',
                               metadata={'user_id': USER_ID, 'konami_id': 'oldkonami'})
    if passport_optional:
        _optional_passport(cup)
    with pytest.raises(qj.QuickJoinError) as error:
        _join(cup, _player(django_user_model, 'thief'), {'user_id': USER_ID})
    assert error.value.code == 'identity_in_use'
    assert not Registration.objects.filter(tournament=cup).exists()


def test_a_blank_identifier_can_be_completed_but_never_replaced(cup, django_user_model):
    user = _player(django_user_model, 'late')
    passport = GameProfile.objects.create(user=user, game=cup.game, ign='late', metadata={'user_id': USER_ID})
    base = {'user_id': USER_ID, 'platform': 'MOBILE'}
    ok, errors = validate_passport_payload(cup.game, {**base, 'konami_id': 'late99'}, True, passport)
    assert ok, errors
    ok, errors = validate_passport_payload(cup.game, {**base, 'user_id': 'ABCD-999-999-999'}, True, passport)
    assert not ok and 'user_id' in errors


def test_a_free_solo_event_has_no_hidden_default_phone_question(cup):
    assert TOCSettingsService.get_form_configuration(cup)['communication_channels'] == []
    assert TournamentFormConfiguration.get_or_create_for_tournament(cup).get_communication_channels() == []


def test_group_results_are_frozen_for_every_writer_once_playoffs_exist(cup, django_user_model, monkeypatch):
    from apps.brackets.models import Bracket
    a, b = _player(django_user_model, 'a'), _player(django_user_model, 'b')
    group_match = Match.objects.create(tournament=cup, round_number=1, match_number=1, participant1_id=a.id,
                                       participant2_id=b.id, participant1_score=2, participant2_score=0,
                                       winner_id=a.id, loser_id=b.id, state=Match.COMPLETED,
                                       lobby_info={'group_id': 7})
    group_match.participant1_score = 3
    group_match.save()  # no playoffs yet
    Match.objects.create(tournament=cup, round_number=1, match_number=2, state=Match.SCHEDULED,
                         bracket=Bracket.objects.create(tournament=cup))
    group_match.winner_id, group_match.loser_id = b.id, a.id
    with pytest.raises(ValidationError):
        group_match.save()
    with pytest.raises(ValidationError):
        group_match.full_clean(exclude=['lobby_info'])  # what the admin form runs
    group_match.refresh_from_db()
    group_match.stream_url = 'https://example.com/live'
    group_match.save()  # anything but the result stays editable


@pytest.mark.django_db
def test_team_registration_api_applies_the_form_gates():
    from rest_framework.test import APIClient

    from apps.tournaments.models import Registration, Tournament
    from apps.tournaments.tests.test_adapter_integration import (
        create_game, create_team_with_roster, create_tournament, create_user,
    )

    game = create_game(slug="team-api", min_team_size=2, max_team_size=2)
    tournament = create_tournament(game, slug="team-api-cup")
    owner, stranger = create_user("team_api_owner"), create_user("team_api_stranger")
    team = create_team_with_roster(game, owner, active_players=2, slug="team-api-team")
    client = APIClient()

    def register(user):
        client.force_authenticate(user)
        return client.post("/api/tournaments/registrations/team/",
                           {"tournament_id": tournament.id, "team_id": team.id}, format="json", secure=True)

    assert register(stranger).status_code == 400
    Tournament.objects.filter(pk=tournament.pk).update(status=Tournament.DRAFT)
    assert register(owner).status_code == 400
    assert not Registration.objects.filter(tournament=tournament).exists()

    Tournament.objects.filter(pk=tournament.pk).update(status=Tournament.REGISTRATION_OPEN)
    assert register(owner).status_code == 201


@pytest.mark.django_db
def test_organizer_results_are_recorded_and_need_a_result():
    from apps.tournaments.api.toc.matches_service import TOCMatchesService
    from apps.tournaments.models import Match
    from apps.tournaments.tests.test_adapter_integration import create_game, create_tournament, create_user

    tournament = create_tournament(create_game(slug="toc-manual"), slug="toc-manual-cup")
    organizer, one, two = tournament.organizer, create_user("toc_one"), create_user("toc_two")
    match = Match.objects.create(tournament=tournament, round_number=1, match_number=1,
                                 participant1_id=one.id, participant2_id=two.id)
    with pytest.raises(ValueError):
        TOCMatchesService.force_complete(match.pk, tournament, user_id=organizer.id)

    TOCMatchesService.submit_score(match.pk, tournament, p1_score=2, p2_score=1, user_id=organizer.id)

    match.refresh_from_db()
    entry = match.lobby_info["evidence_timeline"][-1]
    assert (entry["action"], entry["user_id"], entry["automated"]) == ("organizer_result", organizer.id, False)


@pytest.mark.django_db
def test_defaults_migration_never_leaves_a_game_without_a_required_identifier():
    from importlib import import_module

    from django.apps import apps as django_apps
    from django.core import serializers

    from apps.games.models import GamePlayerIdentityConfig
    from apps.tournaments.tests.test_adapter_integration import create_game

    from apps.games.models import Game

    modern, legacy = create_game(slug="ids-game"), create_game(slug="old-game")  # short codes must differ
    Game.objects.filter(pk=modern.pk).update(slug="efootball-ids")
    Game.objects.filter(pk=legacy.pk).update(slug="efootball-old")
    for game, name, required in ((modern, "user_id", False), (modern, "konami_id", True), (modern, "username", True),
                                 (legacy, "username", True)):
        GamePlayerIdentityConfig.objects.create(game=game, field_name=name, display_name=name, is_required=required)
    rows = lambda: list(GamePlayerIdentityConfig.objects.order_by("pk").values())  # noqa: E731
    before = rows()
    backup = serializers.serialize("json", GamePlayerIdentityConfig.objects.all())

    import_module("apps.games.migrations.0015_efootball_casual_identity_defaults").apply(django_apps, None)

    required = set(GamePlayerIdentityConfig.objects.filter(is_required=True).values_list("game__slug", "field_name"))
    assert required == {("efootball-ids", "user_id"), ("efootball-old", "username")}
    for row in serializers.deserialize("json", backup):  # what `loaddata` does with the pre-migration dump
        row.save()
    stamps = ("created_at", "updated_at")  # Django JSON keeps milliseconds only
    assert [{k: v for k, v in r.items() if k not in stamps} for r in rows()] == [
        {k: v for k, v in r.items() if k not in stamps} for r in before]
