from django.utils.translation import gettext_lazy as _
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from apps.core.models import AuditLog
from apps.core.services import audit
from apps.core.ui import yesno
from apps.core.views import FormPage, ListPage, ModelFormPage
from apps.core.roles import ROLE_LABELS

from . import forms

MANAGE = "core.manage_users"


def _set_role(user, role):
    user.groups.set([Group.objects.get(name=role)])


class UserList(ListPage):
    permission_required = MANAGE
    model = User
    title = _("المستخدمون")
    headers = (_("المستخدم"), _("الاسم"), _("الدور"), _("فعّال"))
    search_fields = ("username", "first_name", "last_name")
    create_url, create_perm = "user_create", MANAGE
    row_actions = ((_("تعديل"), "user_edit", "outline-primary", MANAGE),
                   (_("كلمة المرور"), "user_password", "outline-secondary", MANAGE))

    def base_queryset(self):
        return User.objects.prefetch_related("groups").order_by("username")

    def row(self, o):
        g = o.groups.first()
        return [o.username, o.get_full_name() or "—", ROLE_LABELS.get(g.name, g.name) if g else "—", yesno(o.is_active)]


class UserCreate(FormPage):
    permission_required = MANAGE
    form_class = forms.UserCreateForm
    title = _("مستخدم جديد")
    success_url_name = "user_list"

    @transaction.atomic
    def perform(self, form):
        u = form.save(commit=False)
        u.set_password(form.cleaned_data["password"])
        u.save()
        _set_role(u, form.cleaned_data["role"])
        audit(self.request.user, AuditLog.Action.ADMIN_EDIT, u, _("إنشاء مستخدم %(user)s بدور %(role)s") % {"user": u.username, "role": form.cleaned_data["role"]})


class UserEdit(ModelFormPage):
    permission_required = MANAGE
    model = User
    form_class = forms.UserEditForm
    success_url_name = "user_list"
    title = _("تعديل مستخدم")

    @transaction.atomic
    def perform(self, form):
        u = form.instance
        if u.pk == self.request.user.pk and (not form.cleaned_data["is_active"]):
            raise ValidationError(_("لا يمكنك تعطيل حسابك الحالي."))
        if u.pk == self.request.user.pk and form.cleaned_data["role"] != "Admin" and not u.is_superuser:
            raise ValidationError(_("لا يمكنك إزالة دور المدير عن حسابك الحالي."))
        form.save()
        _set_role(u, form.cleaned_data["role"])
        audit(self.request.user, AuditLog.Action.ADMIN_EDIT, u,
              _("تعديل مستخدم %(user)s: دور=%(role)s فعّال=%(active)s") % {
                  "user": u.username, "role": form.cleaned_data["role"], "active": u.is_active})


class UserPassword(FormPage):
    permission_required = MANAGE
    form_class = forms.PasswordResetForm
    title = _("تعيين كلمة مرور")
    success_url_name = "user_list"

    def get_target(self):
        return get_object_or_404(User, pk=self.kwargs["pk"])

    def get_form_kwargs(self):
        kw = super().get_form_kwargs()
        kw["user"] = self.get_target()
        return kw

    def perform(self, form):
        u = self.get_target()
        u.set_password(form.cleaned_data["password"])
        u.save()
        audit(self.request.user, AuditLog.Action.ADMIN_EDIT, u, _("إعادة تعيين كلمة مرور %(user)s") % {"user": u.username})
