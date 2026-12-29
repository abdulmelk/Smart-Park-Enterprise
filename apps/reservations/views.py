from datetime import date, datetime, time

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from apps.core.ui import badge, btn, dt, join_html, post_btn
from apps.core.views import FormPage, ListPage, PermMixin
from apps.parking.models import ParkingFacility
from apps.parking.services import refresh_reserved_spaces

from .forms import ReservationForm
from .models import Reservation
from .services import EARLY_ARRIVAL, cancel_reservation, convert_to_session, create_reservation, update_reservation

MANAGE = "core.manage_reservations"
PHASE_COLOR = {"upcoming": "info", "active": "warning", "completed": "success", "cancelled": "secondary", "expired": "danger"}
PHASE_LABEL = {"upcoming": _("قادم"), "active": _("نشط"), "completed": _("منفّذ"), "cancelled": _("ملغى"), "expired": _("منتهٍ")}


def can_convert(res, now=None):
    now = now or timezone.now()
    return res.status == Reservation.Status.ACTIVE and res.start_time - EARLY_ARRIVAL <= now < res.end_time


class ReservationList(ListPage):
    permission_required = MANAGE
    model = Reservation
    title = _("الحجوزات")
    headers = (_("#"), _("العميل"), _("السيارة"), _("المكان"), _("البداية"), _("النهاية"), _("الحالة"), "")
    search_fields = ("vehicle__plate_number", "customer__full_name")
    create_url, create_perm, create_label = "reservation_create", MANAGE, _("حجز جديد")

    def get_filters(self):
        return [("phase", _("الحالة"), [(k, PHASE_LABEL[k]) for k in Reservation.PHASES]),
                ("facility", _("الموقف"), [(f.pk, f.name) for f in ParkingFacility.objects.all()]),
                ("date", _("التاريخ"), "date")]

    def base_queryset(self):
        refresh_reserved_spaces()           # also marks overdue reservations as expired
        return Reservation.objects.select_related("customer", "vehicle", "parking_space__parking_zone")

    def apply_filters(self, qs):
        g, now = self.request.GET, timezone.now()
        phase = g.get("phase")
        if phase == "upcoming":
            qs = qs.filter(status=Reservation.Status.ACTIVE, start_time__gt=now)
        elif phase == "active":
            qs = qs.filter(status=Reservation.Status.ACTIVE, start_time__lte=now, end_time__gt=now)
        elif phase in ("completed", "cancelled", "expired"):
            qs = qs.filter(status=phase)
        if g.get("facility", "").isdigit():
            qs = qs.filter(parking_space__parking_zone__parking_level__parking_facility_id=g["facility"])
        if g.get("date"):
            try:
                day = date.fromisoformat(g["date"])
                tz = timezone.get_current_timezone()
                d_start = timezone.make_aware(datetime.combine(day, time.min), tz)
                d_end = timezone.make_aware(datetime.combine(day, time.max), tz)
                qs = qs.filter(start_time__lte=d_end, end_time__gte=d_start)      # reservations overlapping that day
            except ValueError:
                pass
        return qs.order_by("start_time") if phase in ("upcoming", "active") or g.get("date") else qs

    def row(self, o):
        now, phase = timezone.now(), o.phase()
        parts = []
        if phase in ("upcoming", "active"):
            parts.append(btn(_("تعديل"), reverse("reservation_edit", args=[o.pk]), "outline-primary"))
            parts.append(post_btn(self.request, _("إلغاء"), reverse("reservation_cancel", args=[o.pk]), "outline-danger",
                                  _("إلغاء هذا الحجز؟")))
        if can_convert(o, now) and self.request.user.has_perm("core.register_entry"):
            parts.append(post_btn(self.request, _("تحويل إلى جلسة"), reverse("reservation_convert", args=[o.pk]),
                                  "success", _("تحويل الحجز إلى جلسة وقوف الآن؟")))
        actions = join_html(*parts)
        return [o.pk, o.customer.full_name, o.vehicle.plate_number, str(o.parking_space), dt(o.start_time),
                dt(o.end_time), badge(PHASE_LABEL[phase], PHASE_COLOR[phase]), actions]


class ReservationCreate(FormPage):
    permission_required = MANAGE
    form_class = ReservationForm
    title = _("حجز جديد")
    submit_label = _("إنشاء الحجز")
    success_url_name = "reservation_list"
    success_message = _("تم إنشاء الحجز.")
    breadcrumbs = ((_("الحجوزات"), "/reservations/"), (_("حجز جديد"), None))

    def perform(self, form):
        d = form.cleaned_data
        create_reservation(self.request.user, d["customer"], d["vehicle"], d["parking_space"], d["start_time"], d["end_time"])


class ReservationEdit(FormPage):
    permission_required = MANAGE
    form_class = ReservationForm
    title = _("تعديل الحجز")
    success_url_name = "reservation_list"
    success_message = _("تم تعديل الحجز.")
    breadcrumbs = ((_("الحجوزات"), "/reservations/"), (_("تعديل الحجز"), None))

    def get_reservation(self):
        return get_object_or_404(Reservation.objects.select_related("customer", "vehicle", "parking_space"), pk=self.kwargs["pk"])

    def get_form_kwargs(self):
        kw = super().get_form_kwargs()
        res = self.get_reservation()
        kw["reservation"] = res
        if self.request.method == "GET":
            tz = timezone.get_current_timezone()
            kw["initial"] = {"customer": res.customer_id, "vehicle": res.vehicle_id, "parking_space": res.parking_space_id,
                             "start_time": timezone.localtime(res.start_time, tz).strftime("%Y-%m-%dT%H:%M"),
                             "end_time": timezone.localtime(res.end_time, tz).strftime("%Y-%m-%dT%H:%M")}
        return kw

    def perform(self, form):
        d = form.cleaned_data
        update_reservation(self.request.user, self.get_reservation(), d["customer"], d["vehicle"], d["parking_space"],
                           d["start_time"], d["end_time"])


class ReservationCancel(PermMixin, View):
    permission_required = MANAGE
    http_method_names = ["post"]

    def post(self, request, pk):
        res = get_object_or_404(Reservation, pk=pk)
        try:
            cancel_reservation(request.user, res)
            messages.success(request, _("تم إلغاء الحجز."))
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        nxt = request.POST.get("next")
        if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
            return redirect(nxt)
        return redirect("reservation_list")


class ReservationConvert(PermMixin, View):
    """POST-only. Needs the entry permission because it opens a parking session."""
    permission_required = "core.register_entry"
    http_method_names = ["post"]

    def post(self, request, pk):
        res = get_object_or_404(Reservation, pk=pk)
        try:
            session = convert_to_session(request.user, res)
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
            ref = request.META.get("HTTP_REFERER")
            if ref and url_has_allowed_host_and_scheme(ref, allowed_hosts={request.get_host()}):
                return redirect(ref)
            return redirect("sessions_active")
        messages.success(request, _("تم تحويل الحجز إلى جلسة وقوف."))
        return redirect("session_detail", pk=session.pk)
