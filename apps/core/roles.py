"""Role -> permission mapping (Django Groups)."""
from django.utils.translation import gettext_lazy as _
from django.contrib.auth.models import Group, Permission

ROLE_PERMISSIONS = {
    "Admin": [
        "manage_users", "manage_parking", "manage_pricing", "view_customers", "manage_customers",
        "manage_reservations", "view_spaces", "register_entry", "register_exit", "view_sessions",
        "process_payment", "view_invoices", "view_reports", "view_audit",
        "manage_exchange_rate",
    ],
    "Manager": [
        "manage_parking", "manage_pricing", "view_customers", "manage_customers", "manage_reservations",
        "view_spaces", "view_sessions", "view_invoices", "view_reports", "manage_exchange_rate",
    ],
    "Operator": ["view_spaces", "view_customers", "register_entry", "register_exit", "view_sessions"],
    "Cashier": ["view_sessions", "process_payment", "view_invoices"],
    "Customer": [],          # portal accounts: no staff permissions — every admin view denies by default
}

ROLE_LABELS = {"Admin": _("مدير النظام"), "Manager": _("مدير"), "Operator": _("مشغّل"), "Cashier": _("أمين صندوق"),
               "Customer": _("عميل")}


def setup_roles():
    for role, codenames in ROLE_PERMISSIONS.items():
        group, _created = Group.objects.get_or_create(name=role)
        perms = Permission.objects.filter(content_type__app_label="core", codename__in=codenames)
        group.permissions.set(perms)
