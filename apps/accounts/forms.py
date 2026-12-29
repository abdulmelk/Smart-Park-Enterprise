from django.utils.translation import gettext_lazy as _
from django import forms
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password

from apps.core.forms import BForm, BModelForm
from apps.core.roles import ROLE_LABELS

ROLE_CHOICES = [(k, v) for k, v in ROLE_LABELS.items()]


class UserCreateForm(BModelForm):
    role = forms.ChoiceField(label=_("الدور"), choices=ROLE_CHOICES)
    password = forms.CharField(label=_("كلمة المرور"), widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]

    def clean_password(self):
        pw = self.cleaned_data["password"]
        validate_password(pw)
        return pw


class UserEditForm(BModelForm):
    role = forms.ChoiceField(label=_("الدور"), choices=ROLE_CHOICES)

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "is_active"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        if self.instance.pk:
            g = self.instance.groups.first()
            self.fields["role"].initial = g.name if g else None
        self.order_fields(["first_name", "last_name", "email", "role", "is_active"])


class PasswordResetForm(BForm):
    password = forms.CharField(label=_("كلمة المرور الجديدة"), widget=forms.PasswordInput)

    def __init__(self, *a, user=None, **kw):
        super().__init__(*a, **kw)
        self.user = user

    def clean_password(self):
        pw = self.cleaned_data["password"]
        validate_password(pw, self.user)
        return pw
