from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.ActiveSessions.as_view(), name="sessions_active"),
    path("history/", v.SessionHistory.as_view(), name="sessions_history"),
    path("entry/", v.EntryView.as_view(), name="session_entry"),
    path("<int:pk>/", v.SessionDetail.as_view(), name="session_detail"),
    path("<int:pk>/exit/", v.ExitView.as_view(), name="session_exit"),
]
