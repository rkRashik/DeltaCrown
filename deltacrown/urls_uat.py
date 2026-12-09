"""UAT-only routes in front of the normal site. Loaded only by deltacrown.settings_uat."""
from django.urls import path

from apps.common import uat
from deltacrown.urls import urlpatterns as site_urls

urlpatterns = [
    path("__uat__/", uat.console, name="uat_console"),
    path("__uat__/inbox/", uat.inbox, name="uat_inbox"),
    path("__uat__/guide/", uat.guide, name="uat_guide"),
    path("__uat__/join/<slug:slug>/", uat.join, name="uat_join"),
    path("__uat__/as/<slug:who>/", uat.login_as, name="uat_login_as"),
] + site_urls
