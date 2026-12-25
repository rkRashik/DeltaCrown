# deltacrown/urls.py
from importlib import import_module

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse
from django.urls import include, path
from apps.common.dev_only import dev_only
from .views import healthz, readiness, test_game_assets
from .lifecycle_cron import lifecycle_cron
from django.views.generic import TemplateView
from apps.search import views as search_views
from apps.siteui import views as site_views
from apps.siteui.pwa_views import (
    hub_install_view,
    hub_launch_view,
    hub_manifest_view,
    service_worker_view,
    web_manifest_view,
)
from apps.tournaments.views.quick_join import QuickJoinView
from apps.tournaments.views.clips import StandaloneClipUploadView
from apps.support import views as support_views
from apps.common import seo_views
from django.views.generic import RedirectView
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
    TokenVerifyView,
)
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
    SpectacularRedocView,
)

try:
    from apps.notifications.sse import notification_stream as notifications_stream_alias
except Exception:
    notifications_stream_alias = None

# Import competition admin status view (safe - no model queries)
from apps.competition.admin import competition_admin_status
from apps.staffconsole import views as control_views

admin.site.index_title = "Database"  # the raw Django admin, opened from OwnLobby Control
# Staff work in OwnLobby Control; the raw Database is for super admins only.
def _database_allowed(request):
    from apps.staffconsole import twofactor
    return (request.user.is_active and request.user.is_superuser
            and (not twofactor.required() or twofactor.is_passed(request)))


admin.site.has_permission = _database_allowed

# User preferences API (consumed by match-room-core.js)
from apps.user_profile.views.settings_api import get_platform_preferences as _user_prefs_view


urlpatterns = [
    # Root + health + PWA manifests/service worker + Dedicated OwnLobby Hub App
    path("", include("apps.siteui.urls")),
    path("manifest.webmanifest", web_manifest_view, name="pwa_manifest"),
    path("hub-manifest-kickoff.webmanifest", hub_manifest_view, {"app_key": "kickoff"}, name="hub_pwa_manifest_kickoff"),
    path("app/kickoff/", hub_install_view, {"app_key": "kickoff"}, name="hub_app_install_kickoff"),
    path("app/kickoff/launch/", hub_launch_view, {"app_key": "kickoff"}, name="hub_app_launch_kickoff"),
    path("app/<slug:app_key>/", hub_install_view, name="hub_app_install"),
    path("app/<slug:app_key>/launch/", hub_launch_view, name="hub_app_launch"),
    path("app/<slug:app_key>/manifest.webmanifest", hub_manifest_view, name="hub_pwa_manifest"),
    path("sw.js", service_worker_view, name="pwa_service_worker"),
    path("healthz/", healthz, name="healthz"),
    path("readiness/", readiness, name="readiness"),  # Module 2.4: Security Hardening

    # Community launch Quick Join (CL-02): organizer-shared, revocable tournament entry link
    path("j/<str:token>/", QuickJoinView.as_view(), name="quick_join"),

    # Share Clips: tournament-specific standalone Messenger guest upload link
    path("clips/<str:token>/", StandaloneClipUploadView.as_view(), name="share_clips_guest"),
    
    # Free-tier lifecycle cron (replaces Celery Beat for critical tasks)
    path("api/lifecycle/cron/", lifecycle_cron, name="lifecycle_cron"),
    
    # Prometheus metrics — only registered when scraping is active.
    # Protect with staff auth; enable via ENABLE_PROMETHEUS_METRICS=1.
    *( [path("metrics/", include("django_prometheus.urls"))] if settings.ENABLE_PROMETHEUS_METRICS else []),
    
    path("test-game-assets/", dev_only(test_game_assets), name="test_game_assets"),
    
    # Phase 9A-30: Custom Game Passport Admin (must come BEFORE Django admin catch-all)
    # Routes /admin/game-passports/* to custom interface instead of Django admin
    path("admin/game-passports/", include("apps.user_profile.urls_admin")),
    
    # Competition admin status (safe, no model queries)
    path("admin/competition/status/",
         staff_member_required(competition_admin_status),
         name="competition_status"),
    path("admin/players/add/", RedirectView.as_view(pattern_name="control:add_player"), name="admin_add_player"),

    # System maintenance panel — before admin catch-all
    path("admin/maintenance/", include(("apps.games.urls_maintenance", "maintenance"), namespace="maintenance")),

    # /admin/ is the one door into OwnLobby Control; sign-in goes through the rate-limited site login
    path("admin/", control_views.admin_entry, name="admin_entry"),
    path("admin/login/", control_views.admin_login, name="admin_login_redirect"),
    path("admin/", admin.site.urls),
    path("account/", include(("apps.accounts.urls", "account"), namespace="account")),

    # Favicon test page
    path("favicon-test/", dev_only(TemplateView.as_view(template_name="favicon_test.html")), name="favicon_test"),

    # Favicon - Direct route for browser default lookup
    path("favicon.ico", RedirectView.as_view(url=settings.STATIC_URL + settings.BRAND["favicon"], permanent=False)),

    # Crawlers / SEO
    path("riot.txt", lambda request: HttpResponse("5bb2f796-8590-4124-9f85-f070879a7cd0", content_type="text/plain")),
    path("robots.txt", seo_views.robots_txt, name="robots_txt"),
    path("sitemap.xml", seo_views.sitemap_index, name="sitemap_index"),
    path("sitemap-<str:section>.xml", seo_views.sitemap_section, name="sitemap_section"),

    # -------------------------------------------------------------------------
    # JWT Authentication API (Phase 2: Real-Time Features & Security)
    # -------------------------------------------------------------------------
    path("api/token/", TokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("api/token/verify/", TokenVerifyView.as_view(), name="token_verify"),

    # -------------------------------------------------------------------------
    # API Documentation (Phase 9, Epic 9.1: API Documentation Generator)
    # Gated behind DEBUG — loading all serializers for schema gen costs ~10-20 MB.
    # -------------------------------------------------------------------------
    *([  # Only expose schema/docs endpoints in DEBUG mode
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
        path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    ] if settings.DEBUG else []),


    # Core apps (explicit)
    # vNext Organizations & Teams (MUST come before legacy teams to override /teams/create/)
    path("", include("apps.organizations.urls")),
    
    # vNext Organizations API (explicitly registered namespace for {% url 'organizations_api:...' %})
    path("api/vnext/", include(("apps.organizations.api.urls", "organizations_api"), namespace="organizations_api")),
    
    # Phase 3A-C: Competition - Match Reporting & Verification (gated by COMPETITION_APP_ENABLED)
    path("competition/", include("apps.competition.urls")),
    
    # Tournament system — player-facing routes
    path("tournaments/", include(("apps.tournaments.urls", "tournaments"), namespace="tournaments")),
    
    # Tournament Operations Center (TOC) — organizer SPA (Sprint 0)
    path("toc/", include("apps.tournaments.urls_toc")),

    # OwnLobby Control: the staff panel (reached through /admin/)
    path("control/", include("apps.staffconsole.urls")),
    
    # REMOVED: Legacy apps.teams URL patterns — apps/teams is now a frozen stub
    # Organizations app handles all /teams/ routes at root level above
    
    path("", include(("apps.games.urls", "games"), namespace="games")),
    
    # API endpoints
    # TOC internal API (Sprint 1+)
    path("api/toc/", include("apps.tournaments.api.toc.urls")),
    # Module 3.1: Registration Flow & Validation API
    path("api/tournaments/", include("apps.tournaments.api.urls")),
    
    # Phase 7, Epic 7.3: Staff & Referee Role System API
    path("api/staffing/", include("apps.api.urls.tournament_staffing_urls")),
    
    # Phase 7, Epic 7.4: Match Operations Command Center API
    path("api/match-ops/", include("apps.api.urls.match_ops_urls")),
    
    # Phase 7, Epic 7.5: Audit Log System API
    path("api/audit-logs/", include("apps.api.urls.audit_log_urls")),
    
    # Phase 7, Epic 7.6: Help & Onboarding API
    path("api/organizer/help/", include("apps.api.urls.help_urls")),
    
    # Phase 8, Epic 8.2: User Stats Service API
    path("api/stats/v1/", include("apps.api.urls.user_stats_urls")),
    
    # Phase 8, Epic 8.3: Team Stats & Ranking API
    path("api/stats/v1/", include("apps.api.urls.team_stats_urls")),
    
    # Phase 8, Epic 8.4: Match History Engine API
    path("api/tournaments/v1/history/", include("apps.api.urls.match_history_urls")),
    
    # Phase 8, Epic 8.5: Advanced Analytics & Leaderboards API
    path("api/", include("apps.api.urls.analytics_urls")),
    
    # Phase B: System API (hub widgets, cross-app utilities)
    path("api/system/", include("apps.api.urls.system_api_urls")),
    
    # Phase 10: Challenge & Bounty competitive system API
    path("api/v1/", include("apps.api.urls.challenge_urls")),

    # Mobile API v1 (Flutter client) — clean envelope-based namespace
    path("api/mobile/v1/", include(("apps.mobile_api.urls", "mobile_api_v1"), namespace="mobile_api_v1")),

    # Crown Contracts (self-challenge missions)
    path("api/v1/contracts/", include(("apps.contracts.urls", "contracts_api"), namespace="contracts_api")),

    # Crown Royale (paid Battle Royale lobbies)
    path("api/v1/royale/", include(("apps.royale.urls", "royale_api"), namespace="royale_api")),

    # User preferences API (consumed by match-room-core.js)
    path("api/v1/user/preferences/", _user_prefs_view, name="api_v1_user_preferences"),
    
    # REMOVED: Legacy apps.teams API — all team APIs now in api/vnext/ (organizations_api)
    
    # Phase G: Spectator Live Views (public read-only tournament/match pages)
    path("spectator/", include(("apps.spectator.urls", "spectator"), namespace="spectator")),

    # NOTE: Mount user_profile AFTER other root-level apps to avoid catch-all conflicts (e.g. /dashboard/)
    # Backwards-compatibility legacy redirects kept below.

    # Optional extras mounted if present
    path("api/notifications/stream/", notifications_stream_alias, name="api_notifications_stream") if notifications_stream_alias else None,
    path("notifications/", include("apps.notifications.urls")) if import_module else None,
    path("", include("apps.dashboard.urls")),
    path("crownstore/", include(("apps.ecommerce.urls", "ecommerce"), namespace="ecommerce")),
    path("", include(("apps.economy.urls", "economy"), namespace="economy")),
    path("ckeditor5/", include("django_ckeditor_5.urls")),
    path("players/<str:username>/", RedirectView.as_view(pattern_name="user_profile:public_profile", permanent=True), name="player_detail"),
    path("search/", search_views.search, name="search"),
    path("privacy/", site_views.privacy, name="privacy"),
    path("terms/", site_views.terms, name="terms"),
    path("cookies/", site_views.cookies, name="cookies"),
    path("", include(("apps.support.urls", "support"), namespace="support")),
    # User profile system mounted last to prevent interference with other root paths
    path("", include(("apps.user_profile.urls", "user_profile"), namespace="user_profile")),
    path("user/u/<str:username>/", RedirectView.as_view(pattern_name="user_profile:public_profile", permanent=True)),
    path("user/me/settings/", RedirectView.as_view(pattern_name="user_profile:settings", permanent=True)),
]

# Optional allauth routing
try:
    import allauth  # type: ignore
    urlpatterns += [path("accounts/", include("allauth.urls"))]
except Exception:
    # Graceful fallbacks for login/signup/logout URLs if allauth is not installed
    urlpatterns += [
        path("accounts/login/", RedirectView.as_view(url="/account/login/", permanent=False)),
        path("accounts/signup/", RedirectView.as_view(url="/account/signup/", permanent=False)),
        path("accounts/logout/", RedirectView.as_view(url="/account/logout/", permanent=False)),
    ]

# Stable per-record routes: serializers/templates keep their existing field.url contract.
from apps.common.media.views import derivative as governed_media_derivative, download as governed_media_download, editor_image
urlpatterns.insert(0, path("files/<str:label>/<str:field_name>/<str:pk>/", governed_media_download, name="governed_media"))

urlpatterns.insert(0, path("files/editor/<str:token>/", editor_image, name="published_editor_media"))
urlpatterns.insert(0, path("files/derived/<str:label>/<str:field_name>/<str:pk>/<str:variant>/<str:ver>.webp", governed_media_derivative, name="governed_media_derivative"))

# Drop any Nones inserted by the conditional line above
urlpatterns = [u for u in urlpatterns if u is not None]

if settings.DEBUG:
    # Serve static files from STATICFILES_DIRS during development
    from django.contrib.staticfiles.urls import staticfiles_urlpatterns
    urlpatterns += staticfiles_urlpatterns()
    # Also serve collected static files for network access
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    # Serve media files
    if getattr(settings, "OWNLOBBY_MEDIA_MODE", "legacy") == "legacy":
        urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
