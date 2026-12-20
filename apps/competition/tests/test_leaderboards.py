"""Tests for leaderboard views (Phase 3A-E)."""
import pytest
from django.urls import reverse
from django.test import override_settings


@pytest.mark.django_db
class TestLeaderboardViews:
    """Test leaderboard views."""
    
    @override_settings(COMPETITION_APP_ENABLED=False)
    def test_leaderboard_global_disabled(self, client):
        """Should show unavailable message when feature disabled."""
        response = client.get(reverse('competition:leaderboard_global'))
        assert response.status_code == 200
        assert b'temporarily unavailable' in response.content.lower()
    
    @override_settings(COMPETITION_APP_ENABLED=True)
    def test_leaderboard_global_enabled(self, client):
        """Should show leaderboard when feature enabled."""
        response = client.get(reverse('competition:leaderboard_global'))
        assert response.status_code == 200
        assert b"team rankings" in response.content.lower()
    
    @override_settings(COMPETITION_APP_ENABLED=True)
    def test_leaderboard_global_tier_filter(self, client):
        """Should accept tier filter parameter."""
        response = client.get(reverse('competition:leaderboard_global') + '?tier=DIAMOND')
        assert response.status_code == 200
    
    @override_settings(COMPETITION_APP_ENABLED=True)
    def test_leaderboard_global_verified_only(self, client):
        """Should accept verified_only parameter."""
        response = client.get(reverse('competition:leaderboard_global') + '?verified_only=1')
        assert response.status_code == 200
    
    @override_settings(COMPETITION_APP_ENABLED=False)
    def test_leaderboard_game_disabled(self, client):
        """Should show unavailable message when feature disabled."""
        response = client.get(reverse('competition:leaderboard_game', kwargs={'game_id': 'LOL'}))
        assert response.status_code == 200
        assert b'temporarily unavailable' in response.content.lower()


@pytest.mark.django_db
class TestOwnGameDefault:
    """A signed-in player lands on the ranking of their own game; ?all=1 opts out."""

    @staticmethod
    def _cfg(game_id, mine):
        from types import SimpleNamespace
        return SimpleNamespace(game_id=game_id, game_name=game_id, display_name=game_id, color='#fff', icon_url=None, logo_url=None, game_pk=1, is_mine=mine)

    @override_settings(COMPETITION_APP_ENABLED=True)
    def test_signed_in_player_is_sent_to_their_game(self, client, django_user_model, monkeypatch):
        from apps.competition import leaderboards
        monkeypatch.setattr(leaderboards, '_get_game_configs_with_colors', lambda user=None: [self._cfg('VAL', True), self._cfg('LOL', False)])
        client.force_login(django_user_model.objects.create_user(username='p1', email='p1@example.com', password='x'))
        response = client.get(reverse('competition:leaderboard_global'))
        assert response.status_code == 302
        assert response.url == reverse('competition:leaderboard_game', kwargs={'game_id': 'VAL'})
        assert client.get(reverse('competition:leaderboard_global') + '?all=1').status_code == 200

    @override_settings(COMPETITION_APP_ENABLED=True)
    def test_visitor_is_not_redirected(self, client, monkeypatch):
        from apps.competition import leaderboards
        monkeypatch.setattr(leaderboards, '_get_game_configs_with_colors', lambda user=None: [self._cfg('VAL', True)])
        assert client.get(reverse('competition:leaderboard_global')).status_code == 200
