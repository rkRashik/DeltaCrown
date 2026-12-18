"""
Tournament Operations Center (TOC) — URL Configuration.

Maps /toc/<slug>/ to the TOC SPA shell.
Future sprints add API endpoints under /api/toc/<slug>/.

Sprint 0 — Foundation Shell
Tracker: S0-B4
"""

from django.urls import path

from apps.tournaments.views.toc import (
    TOCView, TOCFormConfigurationView, TOCRegistrationMethodView, TOCResponseImportView,
)
from apps.tournaments.views.clips import OrganizerDriveOAuthStartView
from apps.tournaments.views.competition import TOCCompetitionView, TOCQuickOpsView

app_name = 'toc'

urlpatterns = [
    path('<slug:slug>/', TOCView.as_view(), name='hub'),
    path('<slug:slug>/form-configuration/', TOCFormConfigurationView.as_view(), name='form_configuration'),
    path('<slug:slug>/registration-method/', TOCRegistrationMethodView.as_view(), name='registration_method'),
    path('<slug:slug>/registration-method/import/', TOCResponseImportView.as_view(), name='response_import'),
    path('<slug:slug>/competition/', TOCCompetitionView.as_view(), name='competition'),
    path('<slug:slug>/quick/', TOCQuickOpsView.as_view(), name='quick'),
    path('<slug:slug>/clips/oauth/start/', OrganizerDriveOAuthStartView.as_view(), name='clips_oauth_start'),
]
