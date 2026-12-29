from django.utils.translation import gettext_lazy as _
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.models import NoDeleteModel
from apps.customers.models import Vehicle
from apps.parking.models import ParkingSpace


class ParkingSession(NoDeleteModel):
    class Status(models.TextChoices):
        ACTIVE = "active", _("نشطة")
        PENDING_PAYMENT = "pending_payment", _("بانتظار الدفع")
        CLOSED = "closed", _("مغلقة")

    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="sessions", verbose_name=_("السيارة"))
    parking_space = models.ForeignKey(ParkingSpace, on_delete=models.PROTECT, related_name="sessions",
                                      verbose_name=_("المكان"))
    entry_time = models.DateTimeField(_("وقت الدخول"))
    exit_time = models.DateTimeField(_("وقت الخروج"), null=True, blank=True)
    status = models.CharField(_("الحالة"), max_length=20, choices=Status.choices, default=Status.ACTIVE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    # Pricing snapshot (frozen at entry)
    applied_hourly_rate = models.DecimalField(max_digits=12, decimal_places=2)
    applied_daily_rate = models.DecimalField(max_digits=12, decimal_places=2)
    applied_grace_period = models.PositiveIntegerField()
    applied_minimum_fee = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    calculated_fee = models.DecimalField(_("الرسوم"), max_digits=12, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    OPEN = ("active", "pending_payment")

    class Meta:
        ordering = ["-entry_time", "-id"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["vehicle"], condition=Q(status__in=["active", "pending_payment"]),
                                    name="one_open_session_per_vehicle"),
            models.UniqueConstraint(fields=["parking_space"], condition=Q(status__in=["active", "pending_payment"]),
                                    name="one_open_session_per_space"),
            models.CheckConstraint(condition=Q(exit_time__isnull=True) | Q(exit_time__gte=F("entry_time")),
                                   name="exit_not_before_entry"),
        ]

    def __str__(self):
        return f"#{self.pk} {self.vehicle}"
