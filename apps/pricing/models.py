from django.utils.translation import gettext_lazy as _
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from apps.parking.models import ParkingFacility

D = Decimal


class PricingRule(models.Model):
    parking_facility = models.ForeignKey(ParkingFacility, on_delete=models.PROTECT, related_name="pricing_rules",
                                         verbose_name=_("الموقف"))
    hourly_rate = models.DecimalField(_("سعر الساعة"), max_digits=12, decimal_places=2, validators=[MinValueValidator(D("0"))])
    daily_rate = models.DecimalField(_("السعر اليومي (سقف 24 ساعة)"), max_digits=12, decimal_places=2,
                                     validators=[MinValueValidator(D("0"))])
    grace_period_minutes = models.PositiveIntegerField(_("فترة السماح (دقيقة)"), default=15)
    minimum_fee = models.DecimalField(_("الحد الأدنى للرسوم"), max_digits=12, decimal_places=2, default=D("0"),
                                      validators=[MinValueValidator(D("0"))])
    is_active = models.BooleanField(_("فعّالة"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["parking_facility", "-is_active", "-id"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["parking_facility"], condition=Q(is_active=True),
                                    name="one_active_rule_per_facility"),
            models.CheckConstraint(condition=Q(hourly_rate__gte=0) & Q(daily_rate__gte=0) & Q(minimum_fee__gte=0),
                                   name="pricing_non_negative"),
        ]

    def __str__(self):
        return f"{self.parking_facility.code}: {self.hourly_rate}/h"
