from django.utils.translation import gettext_lazy as _
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.views.generic import TemplateView

from apps.core.views import PermMixin

from .forms import ConvertForm, RateForm
from .models import ExchangeRate
from .services import get_current_rate, set_rate, syp_to_usd, usd_to_syp


class CurrencyPage(PermMixin, TemplateView):
    """Visible to every signed-in user; only users with manage_exchange_rate can set the rate."""
    permission_required = ()
    template_name = "currency/index.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        rate = get_current_rate()
        convert_form = ConvertForm(self.request.GET or None)
        result = None
        if rate and self.request.GET and convert_form.is_valid():
            amt, cur = convert_form.cleaned_data["amount"], convert_form.cleaned_data["currency"]
            result = ({"syp": amt, "usd": syp_to_usd(amt, rate)} if cur == "SYP"
                      else {"syp": usd_to_syp(amt, rate), "usd": amt})
        can_edit = self.request.user.has_perm("core.manage_exchange_rate")
        ctx.update(rate=rate, convert_form=convert_form, result=result, can_edit=can_edit,
                   rate_form=kw.get("rate_form") or (RateForm() if can_edit else None),
                   history=ExchangeRate.objects.select_related("created_by")[:20],
                   breadcrumbs=((_("أسعار الصرف"), None),))
        return ctx

    def post(self, request, *a, **kw):
        if not request.user.has_perm("core.manage_exchange_rate"):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        form = RateForm(request.POST)
        if form.is_valid():
            try:
                set_rate(request.user, form.cleaned_data["rate"], form.cleaned_data["note"])
                messages.success(request, _("تم تحديث سعر الصرف."))
                return redirect("currency")
            except ValidationError as e:
                form.add_error(None, e)
        return self.render_to_response(self.get_context_data(rate_form=form))
