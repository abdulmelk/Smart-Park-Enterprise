from django.utils.translation import gettext_lazy as _
from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.customers.models import Customer, Vehicle
from apps.parking.models import ParkingSpace


class Reservation(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", _("فعّال")
        CANCELLED = "cancelled", _("ملغى")
        COMPLETED = "completed", _("منفّذ")
        EXPIRED = "expired", _("منتهٍ")

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="reservations", verbose_name=_("العميل"))
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="reservations", verbose_name=_("السيارة"))
    parking_space = models.ForeignKey(ParkingSpace, on_delete=models.PROTECT, related_name="reservations",
                                      verbose_name=_("المكان"))
    start_time = models.DateTimeField(_("البداية"))
    end_time = models.DateTimeField(_("النهاية"))
    status = models.CharField(_("الحالة"), max_length=20, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-start_time"]
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="reservation_valid_range")]

    PHASES = ("upcoming", "active", "completed", "cancelled", "expired")

    def phase(self, now=None):
        """Lifecycle shown to users: upcoming / active / completed / cancelled / expired (computed from time + status)."""
        now = now or timezone.now()
        if self.status == self.Status.CANCELLED:
            return "cancelled"
        if self.status == self.Status.COMPLETED:
            return "completed"
        if self.status == self.Status.EXPIRED or self.end_time <= now:
            return "expired"
        return "upcoming" if self.start_time > now else "active"

    @property
    def is_expired(self):
        return self.phase() == "expired"
