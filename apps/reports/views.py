import csv
from datetime import timedelta

from django import forms
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from apps.core.forms import BForm, DateInput
from apps.core.models import AuditLog
from apps.core.views import PermMixin
from apps.parking.models import ParkingFacility

from .services import GROUPS, REPORTS


class FilterForm(BForm):
    date_from = forms.DateField(label=_("من تاريخ"), required=False, widget=DateInput())
    date_to = forms.DateField(label=_("إلى تاريخ"), required=False, widget=DateInput())
    facility = forms.ModelChoiceField(label=_("الموقف"), required=False, queryset=ParkingFacility.objects.all(),
                                      empty_label=_("الكل"))
    status = forms.ChoiceField(label=_("الحالة"), required=False)

    def __init__(self, *a, uses=(), status_choices=None, **kw):
        super().__init__(*a, **kw)
        if "dates" not in uses:
            del self.fields["date_from"], self.fields["date_to"]
        if "facility" not in uses:
            del self.fields["facility"]
        if "status" in uses:
            self.fields["status"].choices = [("", _("الكل"))] + list(status_choices)
        else:
            del self.fields["status"]
        self._style()

    def clean(self):
        data = super().clean()
        d_from, d_to = data.get("date_from"), data.get("date_to")
        if d_from and d_to and d_from > d_to:
            raise forms.ValidationError(_("تاريخ البداية يجب ألا يكون بعد تاريخ النهاية."))
        return data


def csv_safe(value):
    """Neutralise spreadsheet formula injection: text starting with = + - @ is prefixed with an apostrophe."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


class ReportsIndex(PermMixin, TemplateView):
    permission_required = "core.view_reports"
    template_name = "reports/index.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["groups"] = [(label, [(k, r.title) for k, r in REPORTS.items() if r.group == key]) for key, label in GROUPS]
        ctx["breadcrumbs"] = ((_("التقارير"), None),)
        return ctx


class ReportView(PermMixin, TemplateView):
    """HTML, print and CSV share one code path: same filters, same builder, same permission."""
    permission_required = "core.view_reports"
    template_name = "reports/report.html"

    def get_context_data(self, slug, **kw):
        ctx = super().get_context_data(**kw)
        if slug not in REPORTS:
            raise Http404
        rep = REPORTS[slug]
        data = self.request.GET.copy()
        if "dates" in rep.uses and "date_from" not in data and "date_to" not in data:
            data["date_from"] = (timezone.localdate() - timedelta(days=30)).isoformat()
            data["date_to"] = timezone.localdate().isoformat()
        form = FilterForm(data, uses=rep.uses, status_choices=rep.choices or ())
        valid = form.is_valid()
        exporting = self.request.GET.get("export") == "csv"
        if valid:
            filters = {k: v for k, v in form.cleaned_data.items() if v}
            if exporting:
                filters["_limit"] = None                      # exports are never truncated
            report = rep.fn(filters)
        else:                                                 # never run a report on invalid filters
            report = {"headers": [], "rows": [], "totals": None, "truncated": False}
        ctx.update(title=rep.title, form=form, report=report, slug=slug, valid=valid,
                   generated_at=timezone.now(), filters_text=self._filters_text(form) if valid else "",
                   breadcrumbs=((_("التقارير"), "/reports/"), (rep.title, None)))
        self.report, self.title, self.valid = report, rep.title, valid
        return ctx

    @staticmethod
    def _filters_text(form):
        parts = []
        for name, field in form.fields.items():
            v = form.cleaned_data.get(name)
            if v:
                parts.append(f"{field.label}: {v}")
        return " | ".join(parts)

    def render_to_response(self, context, **kw):
        if self.request.GET.get("export") == "csv":
            if not self.valid:
                return HttpResponseBadRequest("Invalid filters")
            AuditLog.objects.create(user=self.request.user, action=AuditLog.Action.EXPORT, entity_type="Report",
                                    entity_id=context["slug"][:50],
                                    details=f"CSV | {context['filters_text']} | rows={len(self.report['rows'])}")
            resp = HttpResponse(content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = f'attachment; filename="{context["slug"]}.csv"'
            resp.write("\ufeff")
            w = csv.writer(resp)
            w.writerow([csv_safe(h) for h in self.report["headers"]])
            for row in self.report["rows"]:
                w.writerow([csv_safe(c) for c in row])
            if self.report["totals"]:
                w.writerow([csv_safe(c) for c in self.report["totals"]])
            return resp
        return super().render_to_response(context, **kw)
