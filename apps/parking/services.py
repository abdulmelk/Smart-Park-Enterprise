from django.utils.translation import gettext_lazy as _
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.services import audit

from .models import ParkingSpace

S = ParkingSpace.Status


def validate_space_usable(space):
    """Business check: can this space take a new session / reservation?"""
    if not space.is_active:
        raise ValidationError(_("المكان غير فعّال."))
    if not space.parking_zone.parking_level.parking_facility.is_active:
        raise ValidationError(_("الموقف غير فعّال."))
    if space.status == S.MAINTENANCE:
        raise ValidationError(_("المكان تحت الصيانة."))


@transaction.atomic
def set_space_status(user, space, new_status):
    """Manual status change; only Available <-> Maintenance is allowed by hand."""
    space = ParkingSpace.objects.select_for_update().get(pk=space.pk)
    if new_status not in (S.AVAILABLE, S.MAINTENANCE):
        raise ValidationError(_("يمكن تغيير الحالة يدويًا إلى متاح أو صيانة فقط."))
    if space.status in (S.OCCUPIED, S.RESERVED):
        raise ValidationError(_("لا يمكن تغيير حالة مكان مشغول أو محجوز."))
    if space.status != new_status:
        old = space.status
        space.status = new_status
        space.save(update_fields=["status"])
        audit(user, AuditLog.Action.SPACE_STATUS, space, _("حالة المكان %(old)s -> %(new)s") % {"old": old, "new": new_status})
    return space


def refresh_reserved_spaces(now=None):
    """Sync Reserved status with reservations covering `now` (lazy, called on read paths)."""
    from apps.reservations.models import Reservation
    now = now or timezone.now()
    Reservation.objects.filter(status=Reservation.Status.ACTIVE, end_time__lte=now).update(
        status=Reservation.Status.EXPIRED)
    covering = set(Reservation.objects.filter(
        status=Reservation.Status.ACTIVE, start_time__lte=now, end_time__gt=now
    ).values_list("parking_space_id", flat=True))
    with transaction.atomic():
        ParkingSpace.objects.filter(status=S.AVAILABLE, pk__in=covering).update(status=S.RESERVED)
        ParkingSpace.objects.filter(status=S.RESERVED).exclude(pk__in=covering).update(status=S.AVAILABLE)


# ---------------------------------------------------------------- visual parking map (Phase 6)
def build_parking_map(facility_id=None):
    """Facility -> level -> zone -> spaces, all from the database (no static layout).
    Each space carries its open session (if any) so the tile can show the plate."""
    from apps.parking.models import ParkingFacility
    from apps.parksessions.models import ParkingSession

    refresh_reserved_spaces()
    facilities = ParkingFacility.objects.filter(is_active=True)
    if facility_id:
        facilities = facilities.filter(pk=facility_id)
    facilities = facilities.prefetch_related("levels__zones__spaces")
    open_sessions = {s.parking_space_id: s for s in ParkingSession.objects.filter(
        status__in=ParkingSession.OPEN).select_related("vehicle")}
    totals = {st: 0 for st in ParkingSpace.Status.values}
    out = []
    for fac in facilities:
        f_counts = {st: 0 for st in ParkingSpace.Status.values}
        levels = []
        for level in sorted(fac.levels.all(), key=lambda l: l.level_number):
            zones = []
            for zone in sorted(level.zones.all(), key=lambda z: z.code):
                tiles = []
                for sp in sorted(zone.spaces.all(), key=lambda s: s.space_number):
                    tiles.append({"space": sp, "session": open_sessions.get(sp.pk)})
                    if sp.is_active:
                        f_counts[sp.status] += 1
                        totals[sp.status] += 1
                zones.append({"zone": zone, "tiles": tiles})
            levels.append({"level": level, "zones": zones})
        out.append({"facility": fac, "levels": levels, "counts": f_counts, "total": sum(f_counts.values())})
    return {"facilities": out, "totals": totals, "total": sum(totals.values())}


def space_detail(space, user):
    """Server-built description of one space for the map side panel. Returns (title, status, rows, actions)."""
    from django.urls import reverse
    from apps.core.ui import dt, duration, money_text
    from apps.parksessions.models import ParkingSession
    from apps.parksessions.services import preview_fee
    from apps.reservations.models import Reservation

    refresh_reserved_spaces()
    space = ParkingSpace.objects.select_related("parking_zone__parking_level__parking_facility").get(pk=space.pk)
    zone = space.parking_zone
    rows = [(_("الموقف"), zone.parking_level.parking_facility.name), (_("المستوى"), zone.parking_level.name),
            (_("المنطقة"), f"{zone.name} ({zone.code})"), (_("رقم المكان"), space.space_number),
            (_("النوع"), space.get_space_type_display()), (_("الحالة"), space.get_status_display())]
    if not space.is_active:
        rows.append((_("فعّال"), _("لا")))
    actions = []
    session = ParkingSession.objects.filter(parking_space=space, status__in=ParkingSession.OPEN) \
        .select_related("vehicle__customer").first()
    if session:
        rows += [(_("رقم اللوحة"), session.vehicle.plate_number)]
        if user.has_perm("core.view_customers"):
            rows.append((_("العميل"), session.vehicle.customer.full_name))
        rows += [(_("وقت الدخول"), dt(session.entry_time)), (_("مدة الوقوف"), duration(session.entry_time, session.exit_time)),
                 (_("الرسوم"), money_text(preview_fee(session))), (_("الجلسة"), f"#{session.pk} - {session.get_status_display()}")]
        actions.append({"label": _("تفاصيل الجلسة"), "url": reverse("session_detail", args=[session.pk]), "css": "outline-secondary"})
        if session.status == ParkingSession.Status.ACTIVE and user.has_perm("core.register_exit"):
            actions.append({"label": _("تسجيل خروج"), "url": reverse("session_exit", args=[session.pk]), "css": "warning"})
        if session.status == ParkingSession.Status.PENDING_PAYMENT and user.has_perm("core.process_payment"):
            actions.append({"label": _("دفع"), "url": reverse("session_pay", args=[session.pk]), "css": "success"})
    now = timezone.now()
    res = Reservation.objects.filter(parking_space=space, status=Reservation.Status.ACTIVE, end_time__gt=now) \
        .select_related("vehicle", "customer").order_by("start_time").first()
    if res and user.has_perm("core.manage_reservations"):
        rows += [(_("حجز"), f"{res.vehicle.plate_number} - {res.customer.full_name}"),
                 (_("فترة الحجز"), f"{dt(res.start_time)} → {dt(res.end_time)}")]
    if space.status == ParkingSpace.Status.AVAILABLE and space.is_active and user.has_perm("core.register_entry"):
        actions.append({"label": _("تسجيل دخول إلى هذا المكان"), "url": reverse("session_entry") + f"?space={space.pk}", "css": "primary"})
    return f"{zone.code}-{space.space_number}", space.status, rows, actions
