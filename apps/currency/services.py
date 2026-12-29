"""Currency helpers. Base currency = SYP (Syrian pound); USD is derived with a manually entered rate."""
from django.utils.translation import gettext_lazy as _
import contextvars
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.models import AuditLog
from apps.core.services import audit

from .models import ExchangeRate

CENT = Decimal("0.01")
_request_cache = contextvars.ContextVar("exchange_rate_cache", default=None)


def get_current_rate():
    """Latest ExchangeRate or None. Cached per request (see middleware) to avoid repeated queries."""
    cache = _request_cache.get()
    if cache is not None and "rate" in cache:
        return cache["rate"]
    rate = ExchangeRate.objects.first()
    if cache is not None:
        cache["rate"] = rate
    return rate


def invalidate_request_cache():
    cache = _request_cache.get()
    if cache is not None:
        cache.pop("rate", None)


def syp_to_usd(amount, rate=None):
    """`rate` may be an ExchangeRate or a Decimal. Returns Decimal (2 places) or None when no rate exists."""
    if amount is None:
        return None
    rate = get_current_rate() if rate is None else rate
    value = getattr(rate, "rate", rate)
    if not value:
        return None
    return (Decimal(amount) / Decimal(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def usd_to_syp(amount, rate=None):
    rate = get_current_rate() if rate is None else rate
    value = getattr(rate, "rate", rate)
    if not value or amount is None:
        return None
    return (Decimal(amount) * Decimal(value)).quantize(CENT, rounding=ROUND_HALF_UP)


@transaction.atomic
def set_rate(user, rate, note=""):
    try:
        rate = Decimal(str(rate))
    except Exception:
        raise ValidationError(_("سعر الصرف غير صالح."))
    if rate <= 0:
        raise ValidationError(_("سعر الصرف يجب أن يكون أكبر من صفر."))
    obj = ExchangeRate(rate=rate, note=note or "", created_by=user if getattr(user, "is_authenticated", False) else None)
    obj.full_clean(validate_constraints=False)
    obj.save()
    invalidate_request_cache()
    audit(user, AuditLog.Action.RATE_UPDATE, obj, f"1 USD = {obj.rate} SYP")
    return obj
