from django.utils.translation import gettext_lazy as _
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DetailView, TemplateView

from apps.core.ui import btn, dt, duration, money, money_text, status_badge
from apps.core.views import FormPage, ListPage, PermMixin

from . import forms
from .models import ParkingSession
from apps.core.services import normalize_plate
from apps.customers.models import Vehicle
from apps.parking.models import ParkingFacility, ParkingSpace
from apps.parking.services import refresh_reserved_spaces
from apps.pricing.services import breakdown_for_session
from apps.reservations.models import Reservation
from apps.reservations.views import can_convert

from .services import preview_fee, register_entry, request_exit

VIEW = "core.view_sessions"
ST = ParkingSession.Status


def _qs():
    return ParkingSession.objects.select_related("vehicle__customer", "parking_space__parking_zone__parking_level__"
                                                 "parking_facility")


class SessionListBase(ListPage):
    permission_required = VIEW
    model = ParkingSession
    search_fields = ("vehicle__plate_number", "vehicle__customer__full_name", "vehicle__customer__phone")
    headers = ("#", _("اللوحة"), _("العميل"), _("المكان"), _("الدخول"), _("المدة"), _("الرسوم"), _("الحالة"), "")

    def facility_filter(self):
        return ("facility", _("الموقف"), [(f.pk, f.name) for f in ParkingFacility.objects.all()])

    def get_filters(self):
        return [("status", _("الحالة"), ST.choices), self.facility_filter()]

    def base_queryset(self):
        return _qs()

    def apply_filters(self, qs):
        g = self.request.GET
        if g.get("status"):
            qs = qs.filter(status=g["status"])
        if g.get("facility", "").isdigit():
            qs = qs.filter(parking_space__parking_zone__parking_level__parking_facility_id=g["facility"])
        return qs

    def row(self, o):
        user = self.request.user
        fee = preview_fee(o) if o.status != ST.CLOSED or o.calculated_fee is not None else None
        actions = btn(_("تفاصيل"), reverse("session_detail", args=[o.pk]), "outline-secondary")
        if o.status == ST.ACTIVE and user.has_perm("core.register_exit"):
            actions += btn(_("خروج"), reverse("session_exit", args=[o.pk]), "warning")
        if o.status == ST.PENDING_PAYMENT and user.has_perm("core.process_payment"):
            actions += btn(_("دفع"), reverse("session_pay", args=[o.pk]), "success")
        return [o.pk, o.vehicle.plate_number, o.vehicle.customer.full_name, str(o.parking_space), dt(o.entry_time),
                duration(o.entry_time, o.exit_time), money(fee), status_badge(o), actions]


class ActiveSessions(SessionListBase):
    title = _("الجلسات الحالية")
    create_url, create_perm, create_label = "session_entry", "core.register_entry", _("تسجيل دخول")

    def base_queryset(self):
        return _qs().filter(status__in=ParkingSession.OPEN)

    def get_filters(self):
        return [("status", _("الحالة"), [(ST.ACTIVE, _("نشطة")), (ST.PENDING_PAYMENT, _("بانتظار الدفع"))]),
                self.facility_filter()]


class SessionHistory(SessionListBase):
    title = _("سجل الجلسات")
    paginate_by = 20


class SessionDetail(PermMixin, DetailView):
    permission_required = VIEW
    template_name = "sessions/detail.html"

    def get_queryset(self):
        return _qs()

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        s = self.object
        ctx.update(fee=preview_fee(s), bd=breakdown_for_session(s), payments=s.payments.all(), status_html=status_badge(s),
                   breadcrumbs=((_("الجلسات"), reverse("sessions_active")), (f"#{s.pk}", None)))
        return ctx


class EntryView(PermMixin, TemplateView):
    """Two-step entry: (1) look the plate up and see the customer, (2) choose an available space and confirm."""
    permission_required = "core.register_entry"
    template_name = "sessions/entry.html"

    def _space_groups(self, vehicle, facility_id):
        now = timezone.now()
        spaces = ParkingSpace.objects.filter(
            is_active=True, parking_zone__parking_level__parking_facility__is_active=True,
            status__in=[ParkingSpace.Status.AVAILABLE, ParkingSpace.Status.RESERVED],
        ).select_related("parking_zone__parking_level__parking_facility")
        if facility_id:
            spaces = spaces.filter(parking_zone__parking_level__parking_facility_id=facility_id)
        own = set(Reservation.objects.filter(
            status=Reservation.Status.ACTIVE, start_time__lte=now, end_time__gt=now, vehicle=vehicle
        ).values_list("parking_space_id", flat=True))
        groups = {}
        for sp in spaces:
            z = sp.parking_zone
            key = (z.parking_level.parking_facility.name, z.parking_level.name, z.name)
            reserved = sp.status == ParkingSpace.Status.RESERVED
            groups.setdefault(key, []).append({"space": sp, "reserved": reserved, "mine": sp.pk in own,
                                               "selectable": (not reserved) or sp.pk in own})
        return [{"facility": k[0], "level": k[1], "zone": k[2], "items": v} for k, v in sorted(groups.items())]

    def get_context_data(self, form=None, **kw):
        ctx = super().get_context_data(**kw)
        src = self.request.POST if self.request.method == "POST" else self.request.GET
        plate = normalize_plate(src.get("plate_number") or src.get("plate") or "")
        facility_id = src.get("facility", "")
        facility_id = int(facility_id) if facility_id.isdigit() else None
        refresh_reserved_spaces()
        vehicle = open_session = None
        if plate:
            vehicle = Vehicle.objects.select_related("customer").filter(plate_number=plate).first()
            if vehicle:
                open_session = ParkingSession.objects.filter(vehicle=vehicle, status__in=ParkingSession.OPEN).first()
        space_id = src.get("space") or src.get("parking_space") or ""
        ctx.update(plate=plate, searched=bool(plate), vehicle=vehicle, open_session=open_session, form=form,
                   facilities=ParkingFacility.objects.filter(is_active=True), facility_id=facility_id,
                   groups=self._space_groups(vehicle, facility_id) if vehicle and not open_session else [],
                   selected_space=int(space_id) if space_id.isdigit() else None,
                   vehicle_reservations=[(r, can_convert(r)) for r in Reservation.objects.filter(
                       vehicle=vehicle, status=Reservation.Status.ACTIVE, end_time__gt=timezone.now()
                   ).select_related("parking_space").order_by("start_time")] if vehicle else [],
                   breadcrumbs=((_("الجلسات"), reverse("sessions_active")), (_("تسجيل دخول سيارة"), None)))
        return ctx

    def post(self, request, *a, **kw):
        form = forms.EntryForm(request.POST)
        if form.is_valid():
            try:
                s = register_entry(request.user, form.vehicle, form.cleaned_data["parking_space"])
            except ValidationError as e:
                for m in e.messages:
                    form.add_error(None, m)
            else:
                messages.success(request, _("تم تسجيل دخول %(plate)s إلى المكان %(space)s.") % {
                    "plate": s.vehicle.plate_number, "space": s.parking_space})
                return redirect("session_detail", pk=s.pk)
        return self.render_to_response(self.get_context_data(form=form))


class ExitView(FormPage):
    perms_any = ["core.register_exit"]
    permission_required = ()
    form_class = forms.ConfirmForm
    template_name = "sessions/exit.html"
    title = _("تسجيل خروج")
    submit_label = _("تأكيد الخروج")
    success_url_name = "sessions_active"
    confirm_text = _("تأكيد تسجيل الخروج؟ سيتم تثبيت وقت الخروج والرسوم.")

    def get_session(self):
        return get_object_or_404(_qs(), pk=self.kwargs["pk"])

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        s = self.get_session()
        now = timezone.now()
        ctx.update(session=s, fee=preview_fee(s), now=now, bd=breakdown_for_session(s, None if s.exit_time else now),
                   duration=duration(s.entry_time, s.exit_time or now))
        return ctx

    def perform(self, form):
        self.done = request_exit(self.request.user, self.get_session())
        self.success_message = _("تم تسجيل الخروج. الرسوم المستحقة: %(fee)s") % {"fee": money_text(self.done.calculated_fee)}

    def get_success_url(self):
        if self.request.user.has_perm("core.process_payment"):
            return reverse("session_pay", args=[self.done.pk])
        return reverse("sessions_active")
