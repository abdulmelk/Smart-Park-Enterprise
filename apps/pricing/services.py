"""PricingService - the only place where fees are computed (server-side, Decimal only)."""
from django.utils.translation import gettext_lazy as _
import math
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.models import AuditLog
from apps.core.services import audit

from .models import PricingRule

MINUTES_PER_DAY = 24 * 60
CENT = Decimal("0.01")


def compute_breakdown(entry_time, exit_time, hourly_rate, daily_rate, grace_period_minutes, minimum_fee=Decimal("0")):
    """Single source of truth for the fee policy. Returns every step so screens can show *why* the fee is what it is.
    Policy (see BUSINESS_RULES.md): duration rounded up to whole minutes; <= grace -> 0; each started hour is charged;
    every full 24h block costs daily_rate and the remainder is hourly capped at daily_rate; minimum_fee applies when charged."""
    if exit_time < entry_time:
        raise ValidationError(_("وقت الخروج قبل وقت الدخول."))
    hourly, daily, minimum = Decimal(hourly_rate), Decimal(daily_rate), Decimal(minimum_fee)
    minutes = math.ceil((exit_time - entry_time).total_seconds() / 60)
    bd = {"minutes": minutes, "grace": int(grace_period_minutes), "hourly": hourly, "daily": daily, "minimum": minimum,
          "within_grace": minutes <= int(grace_period_minutes), "full_days": 0, "remainder_minutes": 0,
          "remainder_hours": 0, "remainder_cost": Decimal("0"), "capped": False, "subtotal": Decimal("0"),
          "minimum_applied": False}
    if bd["within_grace"]:
        bd["fee"] = Decimal("0.00")
        return bd
    days, rem = divmod(minutes, MINUTES_PER_DAY)
    bd["full_days"], bd["remainder_minutes"] = days, rem
    fee = daily * days
    if rem:
        hours = math.ceil(rem / 60)
        cost = hourly * hours
        bd["remainder_hours"], bd["capped"] = hours, cost > daily
        bd["remainder_cost"] = min(cost, daily)
        fee += bd["remainder_cost"]
    bd["subtotal"] = fee
    if fee < minimum:
        bd["minimum_applied"], fee = True, minimum
    bd["fee"] = fee.quantize(CENT, rounding=ROUND_HALF_UP)
    return bd


def calculate_fee(entry_time: datetime, exit_time: datetime, hourly_rate, daily_rate, grace_period_minutes,
                  minimum_fee=Decimal("0")) -> Decimal:
    return compute_breakdown(entry_time, exit_time, hourly_rate, daily_rate, grace_period_minutes, minimum_fee)["fee"]


def breakdown_for_session(session, at=None):
    """Uses the pricing snapshot stored on the session; `at` defaults to the frozen exit time (or now while parked)."""
    from django.utils import timezone
    at = at or session.exit_time or timezone.now()
    return compute_breakdown(session.entry_time, at, session.applied_hourly_rate, session.applied_daily_rate,
                             session.applied_grace_period, session.applied_minimum_fee)


def calculate_for_session(session, exit_time) -> Decimal:
    """Uses the snapshot stored on the session, never the live PricingRule."""
    return calculate_fee(session.entry_time, exit_time, session.applied_hourly_rate, session.applied_daily_rate,
                         session.applied_grace_period, session.applied_minimum_fee)


def get_active_rule(facility) -> PricingRule:
    rule = PricingRule.objects.filter(parking_facility=facility, is_active=True).first()
    if rule is None:
        raise ValidationError(_("لا توجد قاعدة تسعير فعّالة لهذا الموقف."))
    return rule


@transaction.atomic
def save_rule(user, rule: PricingRule) -> PricingRule:
    """Create/update a rule; keeps a single active rule per facility. Existing sessions keep their snapshot."""
    is_new = rule.pk is None
    if rule.is_active:
        PricingRule.objects.filter(parking_facility=rule.parking_facility, is_active=True) \
            .exclude(pk=rule.pk).update(is_active=False)
    rule.full_clean(exclude=None, validate_constraints=False)
    rule.save()
    audit(user, AuditLog.Action.PRICING, rule,
          _("%(action)s قاعدة: ساعة=%(h)s يوم=%(d)s سماح=%(g)s أدنى=%(m)s فعّالة=%(a)s") % {
              "action": _("إنشاء") if is_new else _("تعديل"), "h": rule.hourly_rate, "d": rule.daily_rate,
              "g": rule.grace_period_minutes, "m": rule.minimum_fee, "a": rule.is_active})
    return rule
