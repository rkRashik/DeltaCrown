"""Completion certificates: one participation certificate per confirmed entrant, only when the organizer enabled them."""
import uuid
from datetime import timedelta
from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from PIL import Image

from apps.tournaments.models import Game, Registration, Tournament
from apps.tournaments.models.certificate import Certificate
from apps.tournaments.services.completion_pipeline import CompletionPipeline

User = get_user_model()
pytestmark = pytest.mark.django_db


def _file(kind):
    out = BytesIO()
    Image.new('RGB', (4, 4)).save(out, kind)
    return out.getvalue()


@pytest.fixture
def render(monkeypatch, settings, tmp_path):
    """The PDF renderer needs Cairo, which is not what is under test."""
    settings.MEDIA_ROOT = str(tmp_path)
    import importlib
    module = importlib.import_module('apps.tournaments.services.certificate_service')
    monkeypatch.setattr(module, 'HAS_REPORTLAB', True)
    monkeypatch.setattr(module.CertificateService, '_render_certificate',
                        lambda self, **kwargs: (_file('PDF'), _file('PNG'), uuid.uuid4()))
    return module


@pytest.fixture
def finished():
    now = timezone.now()
    organizer = User.objects.create_user(username='cc-org', email='cc-org@example.test', password=None)
    player = User.objects.create_user(username='cc-player', email='cc-player@example.test', password=None)
    game = Game.objects.create(name='Certificate Game', slug='certificate-game', is_active=True)
    tournament = Tournament.objects.create(
        name='Certificate Cup', slug='certificate-cup', organizer=organizer, game=game,
        format=Tournament.SINGLE_ELIM, participation_type=Tournament.SOLO, max_participants=8, min_participants=2,
        registration_start=now - timedelta(days=3), registration_end=now - timedelta(days=2),
        tournament_start=now - timedelta(days=1), status=Tournament.COMPLETED)
    Registration.objects.create(tournament=tournament, user=player, status=Registration.CONFIRMED, registration_data={})
    return tournament


def complete(tournament):
    return CompletionPipeline.run(tournament.id, skip_notifications=True)


def test_completing_twice_issues_one_certificate(render, finished):
    complete(finished)
    complete(finished)

    assert Certificate.objects.filter(tournament=finished).count() == 1


@pytest.mark.parametrize('off', ['tournament', 'prizes'])
def test_no_certificates_when_the_organizer_turned_them_off(render, finished, off):
    if off == 'tournament':
        Tournament.objects.filter(pk=finished.pk).update(enable_certificates=False)
    else:
        Tournament.objects.filter(pk=finished.pk).update(config={'prizes': {'certificates_enabled': False}})

    report = complete(finished)

    assert report.certificates_queued == 0
    assert not Certificate.objects.filter(tournament=finished).exists()


def test_a_render_failure_is_reported_and_leaves_no_half_made_certificate(render, finished, monkeypatch):
    monkeypatch.setattr(render.CertificateService, '_render_certificate',
                        lambda self, **kwargs: (b'not a pdf', b'not a png', uuid.uuid4()))

    report = complete(finished)

    assert any('certificates' in error for error in report.errors)
    assert not Certificate.objects.filter(tournament=finished).exists()
