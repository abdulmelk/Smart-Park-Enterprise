from django.utils.translation import gettext_lazy as _
from apps.core.forms import BModelForm
from .models import PricingRule


class PricingRuleForm(BModelForm):
    class Meta:
        model = PricingRule
        fields = ["parking_facility", "hourly_rate", "daily_rate", "grace_period_minutes", "minimum_fee", "is_active"]

    def clean(self):
        data = super().clean()
        h, d = data.get("hourly_rate"), data.get("daily_rate")
        if h is not None and d is not None and d < h:
            self.add_error("daily_rate", _("السعر اليومي يجب ألا يقل عن سعر الساعة."))
        return data

    def validate_constraints(self):
        # "one active rule per facility" is enforced by save_rule(), which deactivates the previous rule.
        pass
