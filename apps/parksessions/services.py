from django.utils.translation import gettext_lazy as _
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.services import audit
from apps.parking.models import ParkingSpace
from apps.parking.services import refresh_reserved_spaces, validate_space_usable
from apps.pricing import services as pricing

from .models import ParkingSession

S = ParkingSpace.Status


@transaction.atomic
def register_entry(user, vehicle, space, now=None, reservation=None):
    """Open a session. With `reservation` the entry is a conversion of that exact reservation (vehicle + space verified)."""
    now = now or timezone.now()
    space = ParkingSpace.objects.select_for_update().select_related(
        "parking_zone__parking_level__parking_facility").get(pk=space.pk)
    refresh_reserved_spaces(now)
    space.refresh_from_db()
    validate_space_usable(space)

    if ParkingSession.objects.filter(vehicle=vehicle, status__in=ParkingSession.OPEN).exists():
        raise ValidationError(_("السيارة لديها جلسة نشطة بالفعل."))
    if space.status == S.OCCUPIED or ParkingSession.objects.filter(parking_space=space,
                                                                   status__in=ParkingSession.OPEN).exists():
        raise ValidationError(_("المكان مشغول."))

    from apps.reservations.models import Reservation
    res = None
    if reservation is not None:
        res = Reservation.objects.select_for_update().get(pk=reservation.pk)
        if res.status != Reservation.Status.ACTIVE or res.vehicle_id != vehicle.pk or res.parking_space_id != space.pk:
            raise ValidationError(_("بيانات الحجز لا تطابق السيارة أو المكان."))
        if space.status == S.RESERVED:     # reserved by this very reservation (no overlap allowed) -> fine
            covering = Reservation.objects.filter(parking_space=space, status=Reservation.Status.ACTIVE,
                                                  start_time__lte=now, end_time__gt=now).first()
            if covering is None or covering.pk != res.pk:
                raise ValidationError(_("المكان محجوز لسيارة أخرى."))
    elif space.status == S.RESERVED:
        res = Reservation.objects.filter(parking_space=space, status=Reservation.Status.ACTIVE,
                                         start_time__lte=now, end_time__gt=now, vehicle=vehicle).first()
        if res is None:
            raise ValidationError(_("المكان محجوز لسيارة أخرى."))
    if res is not None:
        res.status = Reservation.Status.COMPLETED
        res.save(update_fields=["status"])

    rule = pricing.get_active_rule(space.parking_zone.parking_level.parking_facility)
    try:
        with transaction.atomic():
            session = ParkingSession.objects.create(
                vehicle=vehicle, parking_space=space, entry_time=now, status=ParkingSession.Status.ACTIVE,
                created_by=user, applied_hourly_rate=rule.hourly_rate, applied_daily_rate=rule.daily_rate,
                applied_grace_period=rule.grace_period_minutes, applied_minimum_fee=rule.minimum_fee)
    except IntegrityError:
        raise ValidationError(_("تعذر تسجيل الدخول: تعارض مع جلسة نشطة."))
    space.status = S.OCCUPIED
    space.save(update_fields=["status"])
    if res is not None:
        audit(user, AuditLog.Action.RESERVATION_CONVERT, res,
              _("حجز #%(res)s -> جلسة #%(session)s") % {"res": res.pk, "session": session.pk})
    audit(user, AuditLog.Action.ENTRY, session, _("سيارة %(plate)s -> مكان %(space)s") % {"plate": vehicle.plate_number, "space": space})
    return session


def _mark_exit(user, session, now):
    """Freeze exit time + fee (caller holds the transaction and the row lock)."""
    if session.status == ParkingSession.Status.CLOSED:
        raise ValidationError(_("الجلسة مغلقة مسبقًا."))
    if session.status == ParkingSession.Status.ACTIVE:
        session.exit_time = now
        session.calculated_fee = pricing.calculate_for_session(session, now)
        session.status = ParkingSession.Status.PENDING_PAYMENT
        session.save(update_fields=["exit_time", "calculated_fee", "status"])
        audit(user, AuditLog.Action.EXIT, session, _("خروج، الرسوم=%(fee)s") % {"fee": session.calculated_fee})
    return session


@transaction.atomic
def request_exit(user, session, now=None):
    """Operator step: fixes exit time and fee; payment still required to close."""
    now = now or timezone.now()
    session = ParkingSession.objects.select_for_update().get(pk=session.pk)
    if session.status != ParkingSession.Status.ACTIVE:
        raise ValidationError(_("الجلسة ليست نشطة (مغلقة أو بانتظار الدفع)."))
    return _mark_exit(user, session, now)


def preview_fee(session, now=None):
    now = now or timezone.now()
    if session.status == ParkingSession.Status.ACTIVE:
        return pricing.calculate_for_session(session, now)
    return session.calculated_fee
