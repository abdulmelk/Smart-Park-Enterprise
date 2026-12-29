from django.utils.translation import gettext_lazy as _
from apps.core.ui import money, yesno
from apps.core.views import ListPage, ModelFormPage

from . import forms
from .models import PricingRule
from .services import save_rule

MANAGE = "core.manage_pricing"


class PricingList(ListPage):
    permission_required = MANAGE
    model = PricingRule
    title = _("قواعد التسعير")
    headers = (_("الموقف"), _("سعر الساعة"), _("السعر اليومي"), _("فترة السماح"), _("الحد الأدنى"), _("فعّالة"))
    create_url, create_perm = "pricing_create", MANAGE
    row_actions = ((_("تعديل"), "pricing_edit", "outline-primary", MANAGE),)

    def base_queryset(self):
        return PricingRule.objects.select_related("parking_facility")

    def row(self, o):
        return [o.parking_facility, money(o.hourly_rate), money(o.daily_rate), _("%(n)s دقيقة") % {"n": o.grace_period_minutes},
                money(o.minimum_fee), yesno(o.is_active)]


class PricingEdit(ModelFormPage):
    permission_required = MANAGE
    model = PricingRule
    form_class = forms.PricingRuleForm
    success_url_name = "pricing_list"
    title = _("قاعدة تسعير")

    def perform(self, form):
        save_rule(self.request.user, form.save(commit=False))
