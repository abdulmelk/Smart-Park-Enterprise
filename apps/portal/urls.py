from django.urls import path

from . import views

urlpatterns = [
    path("", views.PortalHome.as_view(), name="portal_home"),
    path("reservations/", views.MyReservationsView.as_view(), name="portal_reservations"),
    path("reservations/new/", views.MyReservationCreateView.as_view(), name="portal_reservation_create"),
    path("reservations/<int:pk>/cancel/", views.MyReservationCancelView.as_view(), name="portal_reservation_cancel"),
    path("sessions/", views.MySessionsView.as_view(), name="portal_sessions"),
    path("invoices/", views.MyInvoicesView.as_view(), name="portal_invoices"),
    path("profile/", views.MyProfileView.as_view(), name="portal_profile"),
    path("password/", views.MyPasswordChangeView.as_view(), name="portal_password"),
    path("facilities/", views.FacilitiesView.as_view(), name="portal_facilities"),
    path("facilities/<int:pk>/", views.FacilityDetailView.as_view(), name="portal_facility"),
    path("register/", views.RegisterView.as_view(), name="portal_register"),
    path("login/", views.PortalLoginView.as_view(), name="portal_login"),
    path("logout/", views.PortalLogoutView.as_view(), name="portal_logout"),
]
