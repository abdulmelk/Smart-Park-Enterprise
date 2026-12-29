from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import AuditLog
from apps.core.services import audit
from apps.customers.services import validate_vehicle_owner
from apps.parking.models import ParkingSpace
from apps.parking.services import refresh_reserved_spaces, validate_space_usable
from apps.parksessions.models import ParkingSession

from .models import Reservation

MAX_DURATION = timedelta(days=7)
PAST_TOLERANCE = timedelta(minutes=5)
EARLY_ARRIVAL = timedelta(minutes=15)      # a vehicle may be converted up to 15 minutes before its reservation starts


def _validate_window(start, end, now):
    if end <= start:
        raise ValidationError(_("وقت النهاية يجب أن يكون بعد البداية."))
    if start < now - PAST_TOLERANCE:
        raise ValidationError(_("لا يمكن الحجز في وقت ماضٍ."))
    if end - start > MAX_DURATION:
        raise ValidationError(_("أقصى مدة للحجز 7 أيام."))


def _check_overlap(space, start, end, exclude_pk=None):
    qs = Reservation.objects.filter(parking_space=space, status=Reservation.Status.ACTIVE,
                                    start_time__lt=end, end_time__gt=start)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        raise ValidationError(_("يوجد حجز متداخل لهذا المكان في الفترة المحددة."))


def expire_overdue(now=None):
    """Marks confirmed reservations whose end passed without being used as Expired. Returns how many."""
    now = now or timezone.now()
    n = Reservation.objects.filter(status=Reservation.Status.ACTIVE, end_time__lte=now).update(
        status=Reservation.Status.EXPIRED)
    if n:
        refresh_reserved_spaces(now)
    return n


@transaction.atomic
def create_reservation(user, customer, vehicle, space, start, end, now=None):
    now = now or timezone.now()
    _validate_window(start, end, now)
    validate_vehicle_owner(vehicle, customer)
    space = ParkingSpace.objects.select_for_update().select_related(
        "parking_zone__parking_level__parking_facility").get(pk=space.pk)
    validate_space_usable(space)
    _check_overlap(space, start, end)
    if start <= now and ParkingSession.objects.filter(parking_space=space, status__in=ParkingSession.OPEN).exists():
        raise ValidationError(_("المكان مشغول حاليًا."))
    res = Reservation.objects.create(customer=customer, vehicle=vehicle, parking_space=space, start_time=start,
                                     end_time=end, created_by=user)
    audit(user, AuditLog.Action.RESERVATION_CREATE, res, f"{vehicle.plate_number} / {space} / {start:%Y-%m-%d %H:%M}")
    refresh_reserved_spaces(now)
    return res


@transaction.atomic
def update_reservation(user, reservation, customer, vehicle, space, start, end, now=None):
    """Upcoming: every field can change. Active (already started): only the end time can change.
    Completed / cancelled / expired reservations are immutable."""
    now = now or timezone.now()
    res = Reservation.objects.select_for_update().get(pk=reservation.pk)
    phase = res.phase(now)
    if phase not in ("upcoming", "active"):
        raise ValidationError(_("لا يمكن تعديل هذا الحجز."))
    if phase == "active" and (customer.pk, vehicle.pk, space.pk, start) != (
            res.customer_id, res.vehicle_id, res.parking_space_id, res.start_time):
        raise ValidationError(_("الحجز بدأ بالفعل: يمكن تعديل وقت النهاية فقط."))
    if end <= start:
        raise ValidationError(_("وقت النهاية يجب أن يكون بعد البداية."))
    if end - start > MAX_DURATION:
        raise ValidationError(_("أقصى مدة للحجز 7 أيام."))
    if end <= now:
        raise ValidationError(_("وقت النهاية يجب أن يكون في المستقبل."))
    if phase == "upcoming" and start < now - PAST_TOLERANCE:
        raise ValidationError(_("لا يمكن الحجز في وقت ماضٍ."))
    validate_vehicle_owner(vehicle, customer)
    space = ParkingSpace.objects.select_for_update().select_related(
        "parking_zone__parking_level__parking_facility").get(pk=space.pk)
    validate_space_usable(space)
    _check_overlap(space, start, end, exclude_pk=res.pk)
    before = f"{res.parking_space} {res.start_time:%Y-%m-%d %H:%M}->{res.end_time:%Y-%m-%d %H:%M}"
    res.customer, res.vehicle, res.parking_space, res.start_time, res.end_time = customer, vehicle, space, start, end
    res.save()
    audit(user, AuditLog.Action.RESERVATION_UPDATE, res,
          _("%(before)s إلى %(after)s") % {"before": before, "after": f"{space} {start:%Y-%m-%d %H:%M}->{end:%Y-%m-%d %H:%M}"})
    refresh_reserved_spaces(now)
    return res


@transaction.atomic
def cancel_reservation(user, reservation, now=None):
    reservation = Reservation.objects.select_for_update().get(pk=reservation.pk)
    if reservation.status != Reservation.Status.ACTIVE or reservation.end_time <= (now or timezone.now()):
        raise ValidationError(_("لا يمكن إلغاء هذا الحجز."))
    reservation.status = Reservation.Status.CANCELLED
    reservation.save(update_fields=["status"])
    audit(user, AuditLog.Action.RESERVATION_CANCEL, reservation, _("إلغاء حجز"))
    refresh_reserved_spaces(now)
    return reservation


@transaction.atomic
def convert_to_session(user, reservation, now=None):
    """Vehicle arrived: atomically turn a confirmed reservation into a parking session.
    Verifies the vehicle, the space and the time window; any failure rolls everything back."""
    from apps.parksessions.services import register_entry
    now = now or timezone.now()
    res = Reservation.objects.select_for_update().select_related("vehicle", "parking_space").get(pk=reservation.pk)
    if res.status != Reservation.Status.ACTIVE:
        raise ValidationError(_("لا يمكن تحويل هذا الحجز (ليس فعّالًا)."))
    if res.end_time <= now:
        raise ValidationError(_("انتهى وقت الحجز."))
    if now < res.start_time - EARLY_ARRIVAL:
        raise ValidationError(_("الحجز لم يحن وقته بعد."))
    return register_entry(user, res.vehicle, res.parking_space, now, reservation=res)
