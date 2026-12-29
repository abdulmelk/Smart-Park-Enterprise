from django.utils.translation import gettext_lazy as _
from django.conf import settings
from django.db import models


class NoDeleteQuerySet(models.QuerySet):
    def delete(self):
        raise PermissionError(_("حذف السجلات المالية/التشغيلية غير مسموح"))


class ImmutableQuerySet(NoDeleteQuerySet):
    """No delete AND no bulk update: a queryset `.update()` would bypass the model-level save() protections."""

    def update(self, **kwargs):
        raise PermissionError("هذه السجلات غير قابلة للتعديل الجماعي")

    def bulk_update(self, objs, fields, batch_size=None):
        raise PermissionError("هذه السجلات غير قابلة للتعديل الجماعي")


class AuditLog(models.Model):
    """Append-only operation log. Updates and deletes are rejected."""

    class Action(models.TextChoices):
        ENTRY = "ENTRY", _("دخول سيارة")
        EXIT = "EXIT", _("خروج سيارة")
        PAYMENT = "PAYMENT", _("دفعة")
        PRICING = "PRICING", _("تعديل أسعار")
        RESERVATION_CREATE = "RES_CREATE", _("إنشاء حجز")
        RESERVATION_CANCEL = "RES_CANCEL", _("إلغاء حجز")
        ADMIN_EDIT = "ADMIN_EDIT", _("تعديل إداري")
        RATE_UPDATE = "RATE_UPDATE", _("تحديث سعر الصرف")
        SPACE_STATUS = "SPACE_STATUS", _("تغيير حالة مكان")
        RESERVATION_UPDATE = "RES_UPDATE", _("تعديل حجز")
        RESERVATION_CONVERT = "RES_CONVERT", _("تحويل حجز إلى جلسة")
        EXPORT = "EXPORT", _("تصدير بيانات")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=20, choices=Action.choices)
    entity_type = models.CharField(max_length=50)
    entity_id = models.CharField(max_length=50)
    details = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ImmutableQuerySet.as_manager()   # blocks QuerySet.delete()/update(): audit rows can never be rewritten in bulk

    class Meta:
        ordering = ["-created_at", "-id"]
        default_permissions = ()
        permissions = [
            ("manage_users", "إدارة المستخدمين"),
            ("manage_parking", "إدارة المواقف"),
            ("manage_pricing", "إدارة التسعير"),
            ("view_customers", "عرض/بحث العملاء والسيارات"),
            ("manage_customers", "إدارة العملاء والسيارات"),
            ("manage_reservations", "إدارة الحجوزات"),
            ("view_spaces", "عرض الأماكن المتاحة"),
            ("register_entry", "تسجيل دخول السيارات"),
            ("register_exit", "تسجيل خروج السيارات"),
            ("view_sessions", "عرض الجلسات"),
            ("process_payment", "تسجيل المدفوعات"),
            ("view_invoices", "عرض وطباعة الفواتير"),
            ("view_reports", "عرض التقارير"),
            ("view_audit", "مراجعة سجل التدقيق"),
            ("manage_exchange_rate", "إدارة سعر الصرف"),
        ]

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise PermissionError("AuditLog is append-only")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("AuditLog is append-only")

    def __str__(self):
        return f"{self.action} {self.entity_type}#{self.entity_id}"


class NoDeleteModel(models.Model):
    """Abstract base: records can never be deleted (financial integrity)."""
    objects = NoDeleteQuerySet.as_manager()

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):
        raise PermissionError(_("حذف السجلات المالية/التشغيلية غير مسموح"))


class ImmutableModel(NoDeleteModel):
    """Financial / audit records: no delete, no bulk update (single-row save() rules live on each model)."""
    objects = ImmutableQuerySet.as_manager()

    class Meta:
        abstract = True
