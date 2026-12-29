import logging

from django.utils.translation import gettext_lazy as _
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.html import format_html
from django.views import View
from django.views.generic import FormView, ListView, TemplateView

from .models import AuditLog

logger = logging.getLogger(__name__)


def error_403(request, exception=None):
    is_customer = request.user.is_authenticated and request.user.groups.filter(name="Customer").exists()
    return render(request, "403.html", {"is_customer": is_customer}, status=403)


def error_404(request, exception=None):
    return render(request, "404.html", status=404)


def error_500(request, exception=None):
    """UI 5.2: branded generic page; no exception details are passed to the template."""
    return render(request, "500.html", status=500)


STAFF_LOGIN_LIMIT, STAFF_LOGIN_WINDOW = 5, 600   # UI 5.1: 5 failed logins / 10 min per IP + username


class StaffLoginView(auth_views.LoginView):
    """Staff-only login (UI 3.3): a Customer account is signed back out with a pointer to the portal login.
    UI 5.1: failed attempts are throttled per IP+username (same cache-window mechanism as the portal)."""

    def login_key(self, request):
        from apps.portal.services import client_ip
        return "staff-login:%s:%s" % (client_ip(request), request.POST.get("username", ""))

    def post(self, request, *a, **kw):
        from apps.portal.services import client_ip, throttled
        ip, username = client_ip(request), request.POST.get("username", "")
        if throttled("staff-login:%s:%s" % (ip, username), limit=STAFF_LOGIN_LIMIT):
            logger.warning("staff login throttled ip=%s user=%s", ip, username)   # scalars only — never passwords
            messages.error(request, _("محاولات دخول كثيرة. انتظر عشر دقائق ثم أعد المحاولة."))
            return self.render_to_response(self.get_context_data(form=self.get_form()))
        return super().post(request, *a, **kw)

    def form_invalid(self, form):
        from apps.portal.services import throttle
        throttle(self.login_key(self.request), limit=STAFF_LOGIN_LIMIT, period=STAFF_LOGIN_WINDOW)
        return super().form_invalid(form)

    def form_valid(self, form):
        user = form.get_user()
        if user.groups.filter(name="Customer").exists():
            from django.contrib.auth import logout as auth_logout
            auth_logout(self.request)
            messages.error(self.request, _("هذا الحساب يخص بوابة العملاء — سجّل الدخول من بوابة العملاء."))
            return self.form_invalid(form)
        return super().form_valid(form)


class PermMixin(PermissionRequiredMixin):
    """Anonymous -> login redirect; authenticated without permission -> 403.
    `permission_required` may be a string/list (all required) or set `perms_any` (any one is enough)."""
    perms_any = None
    breadcrumbs = ()

    def has_permission(self):
        user = self.request.user
        if not user.is_authenticated:
            return False
        if self.perms_any:
            return any(user.has_perm(p) for p in self.perms_any)
        return super().has_permission()

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        crumbs = self.breadcrumbs
        if not crumbs and getattr(self, "title", None):
            crumbs = ((self.title, None),)          # every list/form page gets "Home / <title>" automatically
        ctx["breadcrumbs"] = crumbs
        return ctx


class ListPage(PermMixin, ListView):
    """Generic server-rendered table with search, filters and pagination."""
    template_name = "core/list.html"
    paginate_by = 15
    title = ""
    headers = ()
    create_url = None          # url name
    create_perm = None
    create_label = _("إضافة")
    row_actions = ()           # (label, url_name, css_class, perm or None, pass_pk)
    search_fields = ()
    filters = ()               # (param, label, [(value, label), ...]) ; subclasses apply via apply_filters
    empty_text = _("لا توجد بيانات لعرضها.")
    extra_buttons = ()         # (label, url_name, css)

    def base_queryset(self):
        return self.model.objects.all()

    def get_queryset(self):
        qs = self.base_queryset()
        q = (self.request.GET.get("q") or "").strip()
        if q and self.search_fields:
            from django.db.models import Q
            cond = Q()
            for f in self.search_fields:
                cond |= Q(**{f"{f}__icontains": q})
            qs = qs.filter(cond).distinct()
        return self.apply_filters(qs)

    def apply_filters(self, qs):
        return qs

    def paginate_queryset(self, queryset, page_size):
        """Invalid / out-of-range ?page= falls back to the nearest valid page instead of a 404."""
        paginator = self.get_paginator(queryset, page_size, allow_empty_first_page=True)
        try:
            number = int(self.request.GET.get("page") or 1)
        except ValueError:
            number = 1
        page = paginator.page(max(1, min(number, paginator.num_pages)))
        return paginator, page, page.object_list, page.has_other_pages()

    def row(self, obj):
        raise NotImplementedError

    def get_filters(self):
        return self.filters

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        rows = []
        for obj in ctx["object_list"]:
            actions = []
            for label, url_name, css, perm, *rest in self.row_actions:
                if perm is None or user.has_perm(perm):
                    actions.append({"label": label, "url": reverse(url_name, args=[obj.pk]), "css": css})
            rows.append({"cells": self.row(obj), "actions": actions})
        query = self.request.GET.copy()
        query.pop("page", None)
        ctx.update(
            title=self.title, headers=self.headers, rows=rows, has_actions=bool(self.row_actions),
            can_create=bool(self.create_url) and (self.create_perm is None or user.has_perm(self.create_perm)),
            create_url=self.create_url, create_label=self.create_label, empty_text=self.empty_text,
            show_search=bool(self.search_fields), q=self.request.GET.get("q", ""),
            filter_defs=[{"param": p, "label": l, "choices": c, "current": self.request.GET.get(p, "")}
                         for p, l, c in self.get_filters()],
            extra_buttons=self.extra_buttons, querystring=query.urlencode(),
        )
        return ctx


class FormPage(PermMixin, FormView):
    """Generic form page. Subclasses implement `perform(form)`; ValidationError is shown on the form."""
    template_name = "core/form.html"
    title = ""
    submit_label = _("حفظ")
    cancel_url = None
    success_url_name = None
    success_message = _("تم الحفظ بنجاح.")
    confirm_text = None

    def get_success_url(self):
        return reverse(self.success_url_name)

    def perform(self, form):
        raise NotImplementedError

    def form_valid(self, form):
        try:
            self.perform(form)
        except ValidationError as e:
            for m in e.messages:
                form.add_error(None, m)
            return self.form_invalid(form)
        messages.success(self.request, self.success_message)
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(title=self.title, submit_label=self.submit_label, confirm_text=self.confirm_text,
                   cancel_url=self.cancel_url or (reverse(self.success_url_name) if self.success_url_name else "/"))
        return ctx


class ModelFormPage(FormPage):
    """Create/update a model through a ModelForm; `perform` saves via a service when needed."""
    model = None
    pk_url_kwarg = "pk"

    def get_object(self):
        pk = self.kwargs.get(self.pk_url_kwarg)
        if pk is None:
            return None
        try:
            return self.model.objects.get(pk=pk)
        except self.model.DoesNotExist:
            raise Http404

    def dispatch(self, request, *a, **kw):
        self.object = None
        return super().dispatch(request, *a, **kw)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        self.object = self.get_object()
        if self.object is not None:
            kwargs["instance"] = self.object
        return kwargs

    def perform(self, form):
        form.save()


class DashboardView(PermMixin, TemplateView):
    template_name = "core/dashboard.html"
    # Staff-only landing: view_sessions exists in all four staff roles (UI 3.2 blocks Customer here,
    # since a permission-less account must not see the admin shell or recent activity).
    perms_any = ["core.view_sessions"]
    permission_required = ()

    def get_context_data(self, **kwargs):
        from .dashboard import dashboard_context
        ctx = super().get_context_data(**kwargs)
        ctx.update(dashboard_context(self.request.GET, self.request.user))
        ctx["breadcrumbs"] = ()
        return ctx


class AuditLogView(ListPage):
    permission_required = "core.view_audit"
    model = AuditLog
    title = _("سجل التدقيق")
    headers = (_("الوقت"), _("المستخدم"), _("العملية"), _("الكيان"), _("التفاصيل"))
    search_fields = ("details", "user__username", "entity_type")
    paginate_by = 25

    def get_filters(self):
        return [("action", _("العملية"), AuditLog.Action.choices)]

    def base_queryset(self):
        return AuditLog.objects.select_related("user")

    def apply_filters(self, qs):
        a = self.request.GET.get("action")
        return qs.filter(action=a) if a else qs

    def row(self, o):
        from .ui import dt
        return [dt(o.created_at), o.user.get_username() if o.user else "—", o.get_action_display(),
                f"{o.entity_type} #{o.entity_id}", format_html('<span dir="auto">{}</span>', o.details)]
