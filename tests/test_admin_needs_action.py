"""Admin dashboard "Needs your attention": empty queues hidden, non-empty ones link to a filtered list."""
import pytest

from deltacrown.admin_callbacks import _needs_action

pytestmark = pytest.mark.django_db


def test_empty_queues_are_left_out():
    assert all(row["count"] for row in _needs_action(0))
    assert not any(row["label"] == "Registrations to review" for row in _needs_action(0))


def test_registration_queue_links_to_filtered_list():
    row = next(r for r in _needs_action(3) if r["label"] == "Registrations to review")
    assert row["count"] == 3
    assert row["url"].startswith("/admin/tournaments/registration/?status__in=")
