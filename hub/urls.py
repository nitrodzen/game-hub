from django.urls import path
from . import previews, steam, views, platform_views

urlpatterns = [
    path("", views.shell), path("s/<slug:token>/", views.shell),
    path("s/<slug:token>/preview.png", previews.preview),
    path("xbox/return/", platform_views.xbox_return),
    path("api/connections/", platform_views.accounts),
    path("api/psn/start/", platform_views.psn_start),
    path("api/psn/confirm/", platform_views.psn_confirm),
    path("api/xbox/sync/", platform_views.xbox_queue),
    path("api/xbox/start/", platform_views.xbox_start),
    path("api/xbox/confirm/", platform_views.xbox_confirm),
    path("api/connections/<slug:provider>/unlink/", platform_views.unlink),
    path("steam/return/",steam.callback),
    path("api/steam/start/",steam.start), path("api/steam/library/",steam.library),
    path("api/steam/sync/",steam.sync), path("api/steam/select/",steam.select_game),
    path("api/steam/unlink/",steam.unlink),
    path("api/state/", views.state), path("api/shared/<slug:token>/", views.state),
    path("api/account/<slug:action>/", views.account), path("api/games/", views.edit_game),
    path("api/games/<int:pk>/", views.edit_game), path("api/games/<int:pk>/delete/", views.delete_game),
    path("api/games/<int:pk>/schedule/", views.schedule_day),
    path("api/plan-start/", views.suggest_start),
    path("api/platforms/", views.preferences), path("api/metadata/", views.metadata),
    path("api/games/<int:pk>/move/", views.move),
    path("api/sharing/", views.sharing), path("api/catalog/", views.lookup),
]
