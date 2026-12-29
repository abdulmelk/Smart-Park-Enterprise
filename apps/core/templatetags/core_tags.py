from django.utils.translation import gettext_lazy as _
from django import template

from apps.core import ui

register = template.Library()


@register.filter
def money(value):
    """{{ amount|money }} -> SYP + USD equivalent (current rate)."""
    return ui.money(value)


@register.filter
def money_usd(value, usd):
    """{{ p.amount|money_usd:p.amount_usd }} -> uses the USD amount stored with the payment."""
    return ui.money(value, usd=usd)


@register.filter
def rate_num(value):
    return ui._num(value, 0 if value == value.to_integral_value() else 2)


@register.filter
def money_plain_syp(value):
    return ui.money_parts(value, usd=0)[0]


@register.filter
def money_plain_usd(value):
    from django.utils.translation import gettext as _
    return f"{ui._num(value, 2)} {_('دولار أمريكي')}"


@register.filter
def role_label(name):
    """Translate canonical role names using the active interface language."""
    from django.utils.translation import gettext

    # Keep source strings stable instead of resolving gettext_lazy first.
    labels = {
        "Admin": "مدير النظام",
        "Manager": "مدير",
        "Operator": "مشغّل",
        "Cashier": "أمين صندوق",
        "Customer": "عميل",
        # Compatibility with groups created using Arabic names.
        "مدير النظام": "مدير النظام",
        "مدير": "مدير",
        "مشغّل": "مشغّل",
        "أمين صندوق": "أمين صندوق",
        "عميل": "عميل",
    }
    source_label = labels.get(str(name))
    if source_label is None:
        return name
    return gettext(source_label)
