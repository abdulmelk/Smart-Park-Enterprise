from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.ReportsIndex.as_view(), name="reports_index"),
    path("<slug:slug>/", v.ReportView.as_view(), name="report"),
]
