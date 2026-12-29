from django.utils.translation import gettext_lazy as _
from django.shortcuts import get_object_or_404
from django.views.generic import DetailView

from apps.core.models import AuditLog
from apps.core.services import audit
from apps.core.ui import dt, money
from apps.core.views import ListPage, ModelFormPage, PermMixin
from apps.parksessions.models import ParkingSession
from apps.payments.models import Invoice
from apps.reservations.models import Reservation

from . import forms
from .models import Customer, Vehicle
from .services import search_customers, search_vehicles

VIEW, MANAGE = "core.view_customers", "core.manage_customers"


class CustomerList(ListPage):
    permission_required = VIEW
    model = Customer
    title = _("العملاء")
    headers = (_("الاسم"), _("الهاتف"), _("البريد"), _("عدد السيارات"))
    create_url, create_perm = "customer_create", MANAGE
    search_fields = ("full_name",)
    row_actions = ((_("عرض"), "customer_detail", "outline-secondary", VIEW),
                   (_("تعديل"), "customer_edit", "outline-primary", MANAGE))

    def get_queryset(self):
        return search_customers((self.request.GET.get("q") or "").strip()).prefetch_related("vehicles")

    def row(self, o):
        return [o.full_name, o.phone, o.email or "—", o.vehicles.count()]


class CustomerEdit(ModelFormPage):
    permission_required = MANAGE
    model = Customer
    form_class = forms.CustomerForm
    success_url_name = "customer_list"
    title = _("بيانات العميل")

    def perform(self, form):
        obj = form.save()
        audit(self.request.user, AuditLog.Action.ADMIN_EDIT, obj, _("حفظ عميل %(name)s") % {"name": obj.full_name})


class CustomerDetail(PermMixin, DetailView):
    permission_required = VIEW
    model = Customer
    template_name = "customers/detail.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["vehicles"] = self.object.vehicles.all()
        user = self.request.user          # each read-only history section follows its own permission
        if user.has_perm("core.view_sessions"):
            ctx["recent_sessions"] = (ParkingSession.objects.filter(vehicle__customer=self.object)
                                      .select_related("vehicle", "parking_space")[:10])
        if user.has_perm("core.manage_reservations"):
            ctx["recent_reservations"] = (Reservation.objects.filter(customer=self.object)
                                          .select_related("vehicle", "parking_space")[:10])
        if user.has_perm("core.view_invoices"):
            ctx["recent_invoices"] = Invoice.objects.filter(customer=self.object)[:10]
        ctx["breadcrumbs"] = ((_("العملاء"), "/customers/"), (self.object.full_name, None))
        return ctx


class VehicleList(ListPage):
    permission_required = VIEW
    model = Vehicle
    title = _("السيارات")
    headers = (_("اللوحة"), _("العميل"), _("الهاتف"), _("النوع"), _("اللون"))
    create_url, create_perm = "vehicle_create", MANAGE
    search_fields = ("plate_number",)
    row_actions = ((_("تعديل"), "vehicle_edit", "outline-primary", MANAGE),)

    def get_queryset(self):
        return search_vehicles((self.request.GET.get("q") or "").strip())

    def row(self, o):
        return [o.plate_number, o.customer.full_name, o.customer.phone, o.get_vehicle_type_display(), o.color or "—"]


class VehicleEdit(ModelFormPage):
    permission_required = MANAGE
    model = Vehicle
    form_class = forms.VehicleForm
    success_url_name = "vehicle_list"
    title = _("بيانات السيارة")

    def perform(self, form):
        obj = form.save()
        audit(self.request.user, AuditLog.Action.ADMIN_EDIT, obj, _("حفظ سيارة %(plate)s") % {"plate": obj.plate_number})
