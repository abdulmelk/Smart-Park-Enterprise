from django.utils.translation import gettext_lazy as _
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from apps.core.models import ImmutableModel


class ExchangeRate(ImmutableModel):
    """Manual exchange rate: how many Syrian pounds (SYP) equal 1 US dollar. History is kept; latest wins."""
    rate = models.DecimalField(_("سعر الصرف (ليرة سورية مقابل 1 دولار)"), max_digits=14, decimal_places=4,
                               validators=[MinValueValidator(Decimal("0.0001"))])
    note = models.CharField(_("ملاحظة"), max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        default_permissions = ()
        constraints = [models.CheckConstraint(condition=Q(rate__gt=0), name="exchange_rate_positive")]

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise PermissionError("Exchange rates are immutable; add a new rate instead.")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"1 USD = {self.rate} SYP"
