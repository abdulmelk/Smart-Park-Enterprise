from django.utils.translation import gettext_lazy as _
import uuid
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.services import audit
from apps.currency.services import get_current_rate, syp_to_usd
from apps.parking.models import ParkingSpace
from apps.parking.services import refresh_reserved_spaces
from apps.parksessions.models import ParkingSession
from apps.parksessions.services import _mark_exit

from .models import Invoice, Payment


def _next_invoice_number(today):
    prefix = f"INV-{today:%Y%m%d}-"
    last = Invoice.objects.filter(invoice_number__startswith=prefix).order_by("-invoice_number").first()
    n = int(last.invoice_number.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{n:04d}"


def _parse_amount(amount):
    try:
        value = Decimal(str(amount)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(_("مبلغ غير صالح."))
    if value < 0:
        raise ValidationError(_("المبلغ لا يمكن أن يكون سالبًا."))
    return value


@transaction.atomic
def pay_and_close(user, session, amount, method=Payment.Method.CASH, now=None):
    """Atomic settlement: (exit if needed) -> payment -> invoice -> close session -> free space -> audit.
    Any failure rolls everything back. The amount must equal the server-computed fee."""
    now = now or timezone.now()
    session = ParkingSession.objects.select_for_update().select_related("vehicle__customer", "parking_space").get(
        pk=session.pk)
    if session.status == ParkingSession.Status.CLOSED:
        raise ValidationError(_("الجلسة مغلقة مسبقًا."))
    if Payment.objects.filter(parking_session=session, status=Payment.Status.COMPLETED).exists():
        raise ValidationError(_("تم دفع هذه الجلسة مسبقًا."))
    _mark_exit(user, session, now)          # no-op if exit was already requested
    value = _parse_amount(amount)
    if value != session.calculated_fee:
        raise ValidationError(_("المبلغ غير صحيح. المبلغ المستحق: %(fee)s") % {"fee": session.calculated_fee})

    rate_obj = get_current_rate()
    rate_value = rate_obj.rate if rate_obj else None
    usd = syp_to_usd(value, rate_obj)
    try:
        with transaction.atomic():
            payment = Payment.objects.create(
                parking_session=session, amount=value, payment_method=method, status=Payment.Status.COMPLETED,
                paid_at=now, created_by=user, reference_number=f"PAY-{uuid.uuid4().hex[:10].upper()}",
                exchange_rate=rate_value, amount_usd=usd)
    except IntegrityError:
        raise ValidationError(_("دفعة مكررة لهذه الجلسة."))
    invoice = Invoice.objects.create(
        invoice_number=_next_invoice_number(timezone.localdate(now)), payment=payment,
        customer=session.vehicle.customer, total_amount=value, issue_date=timezone.localdate(now),
        exchange_rate=rate_value, total_usd=usd)

    session.status = ParkingSession.Status.CLOSED
    session.closed_by = user
    session.save(update_fields=["status", "closed_by"])
    ParkingSpace.objects.filter(pk=session.parking_space_id).update(status=ParkingSpace.Status.AVAILABLE)
    refresh_reserved_spaces(now)
    audit(user, AuditLog.Action.PAYMENT, payment,
          _("دفع %(amount)s للجلسة #%(session)s، فاتورة %(invoice)s") % {
              "amount": value, "session": session.pk, "invoice": invoice.invoice_number})
    return payment, invoice
