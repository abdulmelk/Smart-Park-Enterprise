from django.utils.translation import gettext_lazy as _
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.generic import DetailView

from apps.core.ui import btn, dt, duration, money, status_badge
from apps.pricing.services import breakdown_for_session
from apps.core.views import FormPage, ListPage, PermMixin
from apps.parksessions.forms import PayForm
from apps.parksessions.models import ParkingSession

from .models import Invoice, Payment
from .services import pay_and_close


class PaymentList(ListPage):
    permission_required = "core.process_payment"
    model = Payment
    title = _("المدفوعات")
    headers = (_("المرجع"), _("الجلسة"), _("اللوحة"), _("المبلغ"), _("الطريقة"), _("الحالة"), _("الوقت"), "")
    search_fields = ("reference_number", "parking_session__vehicle__plate_number")
    extra_buttons = ((_("الجلسات المستحقة"), "sessions_active", "outline-warning"),)

    def get_filters(self):
        return [("status", _("الحالة"), Payment.Status.choices)]

    def base_queryset(self):
        return Payment.objects.select_related("parking_session__vehicle", "invoice")

    def apply_filters(self, qs):
        s = self.request.GET.get("status")
        return qs.filter(status=s) if s else qs

    def row(self, o):
        inv = btn(_("فاتورة"), reverse("invoice_detail", args=[o.invoice.pk]), "outline-secondary") \
            if hasattr(o, "invoice") else ""
        return [o.reference_number, f"#{o.parking_session_id}", o.parking_session.vehicle.plate_number,
                money(o.amount, usd=o.amount_usd), o.get_payment_method_display(), status_badge(o), dt(o.paid_at), inv]


class PayView(FormPage):
    permission_required = "core.process_payment"
    form_class = PayForm
    template_name = "payments/pay.html"
    title = _("تسجيل دفعة")
    submit_label = _("تأكيد الدفع وإصدار الفاتورة")
    success_url_name = "payment_list"
    confirm_text = _("تأكيد استلام المبلغ وإغلاق الجلسة؟")

    def get_session(self):
        return get_object_or_404(ParkingSession.objects.select_related(
            "vehicle__customer", "parking_space"), pk=self.kwargs["pk"])

    def dispatch(self, request, *a, **kw):
        resp = super().dispatch(request, *a, **kw)
        return resp

    def get_initial(self):
        s = self.get_session()
        return {"amount": s.calculated_fee}

    def get(self, request, *a, **kw):
        s = self.get_session()
        if s.status != ParkingSession.Status.PENDING_PAYMENT:
            messages.warning(request, _("هذه الجلسة ليست بانتظار الدفع. سجّل الخروج أولًا أو الجلسة مغلقة."))
            return redirect("sessions_active")
        return super().get(request, *a, **kw)

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        s = self.get_session()
        ctx.update(session=s, fee=s.calculated_fee, bd=breakdown_for_session(s),
                   duration=duration(s.entry_time, s.exit_time))
        return ctx

    def perform(self, form):
        s = self.get_session()
        if s.status != ParkingSession.Status.PENDING_PAYMENT:
            raise ValidationError(_("الجلسة ليست بانتظار الدفع."))
        self.payment, self.invoice = pay_and_close(self.request.user, s, form.cleaned_data["amount"])
        self.success_message = _("تم الدفع وإصدار الفاتورة %(invoice)s.") % {"invoice": self.invoice.invoice_number}

    def get_success_url(self):
        return reverse("invoice_detail", args=[self.invoice.pk])


class InvoiceList(ListPage):
    permission_required = "core.view_invoices"
    model = Invoice
    title = _("الفواتير")
    headers = (_("رقم الفاتورة"), _("العميل"), _("الإجمالي"), _("التاريخ"))
    search_fields = ("invoice_number", "customer__full_name")
    row_actions = ((_("عرض"), "invoice_detail", "outline-primary", "core.view_invoices"),)

    def base_queryset(self):
        return Invoice.objects.select_related("customer")

    def row(self, o):
        return [o.invoice_number, o.customer.full_name, money(o.total_amount, usd=o.total_usd), o.issue_date]


class InvoiceDetail(PermMixin, DetailView):
    permission_required = "core.view_invoices"
    template_name = "payments/invoice.html"

    def get_queryset(self):
        return Invoice.objects.select_related("customer", "payment__parking_session__vehicle",
                                              "payment__parking_session__parking_space")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["breadcrumbs"] = ((_("الفواتير"), reverse("invoice_list")), (self.object.invoice_number, None))
        return ctx
