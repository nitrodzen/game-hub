from django.urls import path
from . import views

urlpatterns = [
    path("", views.shell), path("s/<slug:token>/", views.shell),
    path("api/state/", views.state), path("api/shared/<slug:token>/", views.state),
    path("api/account/<slug:action>/", views.account), path("api/games/", views.edit_game),
    path("api/games/<int:pk>/", views.edit_game), path("api/games/<int:pk>/delete/", views.delete_game),
    path("api/games/<int:pk>/schedule/", views.schedule_day),
    path("api/sharing/", views.sharing), path("api/catalog/", views.lookup),
]
