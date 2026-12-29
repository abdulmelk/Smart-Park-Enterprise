from django.utils.translation import gettext_lazy as _
from django import forms

from apps.core.forms import BForm


class RateForm(BForm):
    rate = forms.DecimalField(label=_("سعر الصرف: كم ليرة سورية تساوي 1 دولار أمريكي"), max_digits=14, decimal_places=4,
                              min_value=0.0001)
    note = forms.CharField(label=_("ملاحظة (اختياري)"), max_length=200, required=False)


class ConvertForm(BForm):
    CURRENCY = [("SYP", _("ليرة سورية")), ("USD", _("دولار أمريكي"))]
    amount = forms.DecimalField(label=_("المبلغ"), max_digits=16, decimal_places=2, min_value=0)
    currency = forms.ChoiceField(label=_("العملة"), choices=CURRENCY)
