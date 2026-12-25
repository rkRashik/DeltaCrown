from django.urls import path

from . import views

app_name = "control"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("hit/", views.hit, name="hit"),
    path("players/add/", views.add_player, name="add_player"),
    path("staff/", views.staff, name="staff"),
    path("two-step/", views.two_factor, name="two_factor"),
    path("security/", views.security, name="security"),
    path("search/", views.search, name="search"),
    path("<slug:key>/", views.section_list, name="section"),
    path("<slug:key>/<int:pk>/", views.section_detail, name="section_detail"),
    path("<slug:key>/<int:pk>/edit/", views.section_edit, name="section_edit"),
    path("<slug:key>/do/<slug:name>/", views.section_action, name="section_action"),
]
