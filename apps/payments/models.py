from django.utils.translation import gettext_lazy as _
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import ImmutableModel
from apps.customers.models import Customer
from apps.parksessions.models import ParkingSession


class Payment(ImmutableModel):
    class Method(models.TextChoices):
        CASH = "cash", _("نقدًا")

    class Status(models.TextChoices):
        PENDING = "pending", _("معلّقة")
        COMPLETED = "completed", _("مكتملة")
        FAILED = "failed", _("فاشلة")
        REFUNDED = "refunded", _("مستردة")

    parking_session = models.ForeignKey(ParkingSession, on_delete=models.PROTECT, related_name="payments",
                                        verbose_name=_("الجلسة"))
    amount = models.DecimalField(_("المبلغ"), max_digits=12, decimal_places=2)
    payment_method = models.CharField(_("الطريقة"), max_length=20, choices=Method.choices, default=Method.CASH)
    status = models.CharField(_("الحالة"), max_length=20, choices=Status.choices, default=Status.COMPLETED)
    paid_at = models.DateTimeField(_("وقت الدفع"), null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    reference_number = models.CharField(_("المرجع"), max_length=30, unique=True)
    exchange_rate = models.DecimalField(_("سعر الصرف المطبّق"), max_digits=14, decimal_places=4, null=True, blank=True)
    amount_usd = models.DecimalField(_("المبلغ بالدولار"), max_digits=14, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["parking_session"], condition=Q(status="completed"),
                                    name="one_completed_payment_per_session"),
            models.CheckConstraint(condition=Q(amount__gte=0), name="payment_amount_non_negative"),
        ]

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            old = Payment.objects.filter(pk=self.pk).first()
            if old and old.status == self.Status.COMPLETED:
                allowed_refund = self.status == self.Status.REFUNDED
                if (old.amount != self.amount or old.parking_session_id != self.parking_session_id
                        or not (self.status == self.Status.COMPLETED or allowed_refund)):
                    raise PermissionError(_("لا يمكن تعديل دفعة مكتملة؛ استخدم عملية استرداد."))
        super().save(*args, **kwargs)

    def __str__(self):
        return self.reference_number


class Invoice(ImmutableModel):
    invoice_number = models.CharField(_("رقم الفاتورة"), max_length=30, unique=True)
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="invoice")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="invoices", verbose_name=_("العميل"))
    total_amount = models.DecimalField(_("الإجمالي"), max_digits=12, decimal_places=2)
    exchange_rate = models.DecimalField(_("سعر الصرف المطبّق"), max_digits=14, decimal_places=4, null=True, blank=True)
    total_usd = models.DecimalField(_("الإجمالي بالدولار"), max_digits=14, decimal_places=2, null=True, blank=True)
    issue_date = models.DateField(_("تاريخ الإصدار"))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issue_date", "-id"]
        default_permissions = ()

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise PermissionError(_("الفواتير غير قابلة للتعديل."))
        super().save(*args, **kwargs)

    def __str__(self):
        return self.invoice_number
