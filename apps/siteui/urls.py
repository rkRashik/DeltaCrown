from django.urls import path
from django.views.generic import RedirectView
from apps.common.dev_only import dev_only
from apps.common.public_cache import anon_page_cache
from .views import home, ui_showcase
from . import views

app_name = 'siteui'

urlpatterns = [
    path("", home, name="homepage"),
    path("", home, name="home"),  # Add alias for 'home' name
    path("ui/", dev_only(ui_showcase), name="ui_showcase"),
    path("about/", views.about, name="about"),
    path("community/", views.community, name="community"),
    path("community/create-post/", views.handle_community_post_creation, name="create_community_post"),

    # Community JSON API (SPA feeds)
    path("community/api/feed/", views.community_api_feed, name="community_api_feed"),
    path("community/api/posts/create/", views.community_api_create_post, name="community_api_create_post"),
    path("community/api/posts/<int:post_id>/like/", views.community_api_like, name="community_api_like"),
    path("community/api/posts/<int:post_id>/comments/", views.community_api_comments, name="community_api_comments"),
    path("community/api/posts/<int:post_id>/delete/", views.community_api_delete_post, name="community_api_delete_post"),
    path("community/api/posts/<int:post_id>/vote/", views.community_api_poll_vote, name="community_api_poll_vote"),
    path("community/api/sidebar/", views.community_api_sidebar, name="community_api_sidebar"),
    path("community/api/user-teams/", views.community_api_user_teams, name="community_api_user_teams"),
    path("community/api/preferences/", views.community_api_preferences, name="community_api_preferences"),
    path("community/api/my-tournaments/", views.community_api_my_tournaments, name="community_api_my_tournaments"),
    path("community/api/my-passports/", views.community_api_my_passports, name="community_api_my_passports"),
    path("legal/community-guidelines/", views.community_guidelines, name="community_guidelines"),

    path("arena/", anon_page_cache(30)(views.watch), name="arena"),
    path("arena/data/", views.arena_async_data, name="arena_data"),
    path("arena/widget/<int:widget_id>/vote/", views.arena_widget_vote, name="arena_widget_vote"),
    path("watch/", RedirectView.as_view(pattern_name="siteui:arena", permanent=True), name="watch"),
    path("newsletter/subscribe/", views.newsletter_subscribe, name="newsletter_subscribe"),
    path("search/suggest/", views.search_suggest, name="search_suggest"),
]
