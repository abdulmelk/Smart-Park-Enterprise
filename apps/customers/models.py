from django.utils.translation import gettext_lazy as _
from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

from apps.core.services import normalize_plate


class Customer(models.Model):
    full_name = models.CharField(_("الاسم الكامل"), max_length=150)
    phone = models.CharField(_("الهاتف"), max_length=30, validators=[
        RegexValidator(r"^[0-9+\-\s]{6,30}$", _("رقم هاتف غير صالح"))])
    email = models.EmailField(_("البريد"), blank=True)
    notes = models.TextField(_("ملاحظات"), blank=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="customer", verbose_name=_("حساب المستخدم"),
                                help_text=_("حساب البوابة المرتبط بالعميل (اختياري)"))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["full_name"]
        default_permissions = ()

    def __str__(self):
        return self.full_name


class Vehicle(models.Model):
    class VehicleType(models.TextChoices):
        CAR = "car", _("سيارة")
        SUV = "suv", _("دفع رباعي")
        MOTORCYCLE = "motorcycle", _("دراجة نارية")
        TRUCK = "truck", _("شاحنة صغيرة")

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="vehicles", verbose_name=_("العميل"))
    plate_number = models.CharField(_("رقم اللوحة"), max_length=20, unique=True,
                                    help_text=_("يُوحَّد تلقائيًا (أحرف كبيرة بدون مسافات)"))
    vehicle_type = models.CharField(_("النوع"), max_length=20, choices=VehicleType.choices, default=VehicleType.CAR)
    color = models.CharField(_("اللون"), max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["plate_number"]
        default_permissions = ()

    def save(self, *args, **kwargs):
        self.plate_number = normalize_plate(self.plate_number)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.plate_number
