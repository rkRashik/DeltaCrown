# tests/test_admin_dashboard.py
"""
Admin dashboard smoke tests — callbacks, environment detection, helpers.

Tests the deltacrown/admin_callbacks.py functions without requiring
a running server or authenticated admin session.
"""
import os
from unittest.mock import patch
from django.test import RequestFactory


class TestEnvironmentCallback:
    """Test environment_callback() detection logic."""

    @patch.dict(os.environ, {"DJANGO_ENV": "production"})
    def test_production_environment(self):
        from deltacrown.admin_callbacks import environment_callback
        request = RequestFactory().get('/admin/')
        assert environment_callback(request) == "Production"

    @patch.dict(os.environ, {"DJANGO_ENV": "staging"})
    def test_staging_environment(self):
        from deltacrown.admin_callbacks import environment_callback
        request = RequestFactory().get('/admin/')
        assert environment_callback(request) == "Staging"

    @patch.dict(os.environ, {"DJANGO_ENV": "development"})
    def test_development_environment(self):
        from deltacrown.admin_callbacks import environment_callback
        request = RequestFactory().get('/admin/')
        assert environment_callback(request) == "Development"

    @patch.dict(os.environ, {"DJANGO_ENV": "testing"})
    def test_unknown_environment_title_cased(self):
        from deltacrown.admin_callbacks import environment_callback
        request = RequestFactory().get('/admin/')
        assert environment_callback(request) == "Testing"


class TestEnvironmentTitle:
    """Test environment_title() tab prefix logic."""

    @patch.dict(os.environ, {"DJANGO_ENV": "production"})
    def test_production_returns_none(self):
        from deltacrown.admin_callbacks import environment_title
        request = RequestFactory().get('/admin/')
        assert environment_title(request) is None

    @patch.dict(os.environ, {"DJANGO_ENV": "staging"})
    def test_staging_returns_uppercase(self):
        from deltacrown.admin_callbacks import environment_title
        request = RequestFactory().get('/admin/')
        assert environment_title(request) == "STAGING"

    @patch.dict(os.environ, {"DJANGO_ENV": "development"})
    def test_development_returns_uppercase(self):
        from deltacrown.admin_callbacks import environment_title
        request = RequestFactory().get('/admin/')
        assert environment_title(request) == "DEVELOPMENT"
