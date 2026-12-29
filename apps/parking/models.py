from django.utils.translation import gettext_lazy as _
from django.db import models

from apps.core.services import normalize_plate  # noqa: F401  (kept for symmetry)


class ParkingFacility(models.Model):
    name = models.CharField(_("الاسم"), max_length=120)
    code = models.CharField(_("الرمز"), max_length=20, unique=True)
    address = models.CharField(_("العنوان"), max_length=255, blank=True)
    description = models.TextField(_("الوصف"), blank=True)
    is_active = models.BooleanField(_("فعّال"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        default_permissions = ()
        verbose_name = _("موقف")

    def __str__(self):
        return self.name


class ParkingLevel(models.Model):
    parking_facility = models.ForeignKey(ParkingFacility, on_delete=models.PROTECT, related_name="levels",
                                         verbose_name=_("الموقف"))
    name = models.CharField(_("الاسم"), max_length=60)
    level_number = models.IntegerField(_("رقم المستوى"))

    class Meta:
        ordering = ["parking_facility", "level_number"]
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["parking_facility", "level_number"],
                                               name="uniq_level_number_per_facility")]

    def __str__(self):
        return f"{self.parking_facility.code} / {self.name}"


class ParkingZone(models.Model):
    parking_level = models.ForeignKey(ParkingLevel, on_delete=models.PROTECT, related_name="zones",
                                      verbose_name=_("المستوى"))
    name = models.CharField(_("الاسم"), max_length=60)
    code = models.CharField(_("الرمز"), max_length=20)

    class Meta:
        ordering = ["parking_level", "code"]
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["parking_level", "code"], name="uniq_zone_code_per_level")]

    def __str__(self):
        return f"{self.parking_level} / {self.code}"

    @property
    def facility(self):
        return self.parking_level.parking_facility


class ParkingSpace(models.Model):
    class SpaceType(models.TextChoices):
        STANDARD = "standard", _("عادي")
        DISABLED = "disabled", _("ذوي الاحتياجات")
        VIP = "vip", _("مميز")
        EV = "ev", _("شحن كهربائي")

    class Status(models.TextChoices):
        AVAILABLE = "available", _("متاح")
        OCCUPIED = "occupied", _("مشغول")
        RESERVED = "reserved", _("محجوز")
        MAINTENANCE = "maintenance", _("صيانة")

    parking_zone = models.ForeignKey(ParkingZone, on_delete=models.PROTECT, related_name="spaces",
                                     verbose_name=_("المنطقة"))
    space_number = models.CharField(_("رقم المكان"), max_length=20)
    space_type = models.CharField(_("النوع"), max_length=20, choices=SpaceType.choices, default=SpaceType.STANDARD)
    status = models.CharField(_("الحالة"), max_length=20, choices=Status.choices, default=Status.AVAILABLE)
    is_active = models.BooleanField(_("فعّال"), default=True)

    class Meta:
        ordering = ["parking_zone", "space_number"]
        default_permissions = ()
        constraints = [models.UniqueConstraint(fields=["parking_zone", "space_number"],
                                               name="uniq_space_number_per_zone")]

    def save(self, *args, **kwargs):
        self.space_number = (self.space_number or "").strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.parking_zone.code}-{self.space_number}"

    @property
    def facility(self):
        return self.parking_zone.parking_level.parking_facility
