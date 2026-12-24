"""
Template parity markers test (Phase 0 Part E - Regression Guards).

Verifies that the Django template for Control Plane contains key markers
from the raw HTML template to ensure 100% parity is maintained.
"""

import pytest
from django.template.loader import get_template


class TestControlPlaneTemplateParity:
    """Verify Control Plane template contains critical markers from raw template."""

    @staticmethod
    def _source():
        from pathlib import Path
        return (Path(__file__).resolve().parents[3] / 'templates/organizations/org/org_control_plane.html').read_text(encoding='utf-8')

    def test_template_contains_unique_markers(self):
        """Settings page root, section panes and the script that saves them."""
        content = self._source()
        for marker in ('id="ocs"', 'data-slug="{{ org_slug }}"', 'data-ocs-form="Profile"', 'data-ocs-staff',
                       'data-ocs-add', 'data-ocs-verify', 'data-ocs-danger="transfer"', 'data-ocs-danger="delete"',
                       'org-settings.js'):
            assert marker in content, marker

    def test_template_has_role_based_visibility(self):
        """Owner-only actions are rendered only for the owner; managers get an explanation instead."""
        content = self._source()
        danger = content[content.index('data-ocs-pane="danger"'):]
        assert '{% if is_owner %}' in danger and 'Only the owner can transfer or delete' in danger
        assert '{% if is_owner %}<option value="MANAGER"' in content  # only the owner can add managers

    def test_template_has_danger_zone_safeguards(self):
        """Transfer and delete need the typed organization name, and delete is blocked while teams exist."""
        content = self._source()
        assert content.count('name="confirm_name"') == 2
        assert 'Transfer ownership' in content and 'Delete organization' in content
        assert '{% if has_any_team %}' in content

    def test_template_extends_base(self):
        """Template must extend base layout."""
        template = get_template('organizations/org/org_control_plane.html')
        content = template.template.source
        
        # Must use Django template inheritance
        assert "{% extends" in content
        assert "{% block" in content
