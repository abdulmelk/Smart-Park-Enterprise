from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from apps.core.views import StaffLoginView

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("i18n/", include("django.conf.urls.i18n")),
    path("login/", StaffLoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("portal/", include("apps.portal.urls")),
    path("", include("apps.core.urls")),
    path("parking/", include("apps.parking.urls")),
    path("customers/", include("apps.customers.urls")),
    path("pricing/", include("apps.pricing.urls")),
    path("sessions/", include("apps.parksessions.urls")),
    path("payments/", include("apps.payments.urls")),
    path("reservations/", include("apps.reservations.urls")),
    path("reports/", include("apps.reports.urls")),
    path("users/", include("apps.accounts.urls")),
    path("currency/", include("apps.currency.urls")),
]

handler403 = "apps.core.views.error_403"
handler404 = "apps.core.views.error_404"
handler500 = "apps.core.views.error_500"
