import logging

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import FormView, TemplateView

from apps.reservations.models import Reservation
from apps.reservations.services import cancel_reservation, create_reservation

from . import services
from .forms import CustomerProfileForm, CustomerRegisterForm, PortalReservationForm, PortalVehicleForm

logger = logging.getLogger(__name__)

PHASE_LABEL = {"upcoming": _("قادم"), "active": _("نشط"), "completed": _("منفّذ"),
               "cancelled": _("ملغى"), "expired": _("منتهٍ")}
PHASE_COLOR = {"upcoming": "info", "active": "warning", "completed": "success",
               "cancelled": "secondary", "expired": "danger"}
GROUP_TITLES = (("upcoming", _("قادمة")), ("active", _("نشطة")), ("past", _("سابقة")))

BOOK_LIMIT, BOOK_WINDOW = 10, 600          # UI 4-C: 10 bookings / 10 min per account
PASSWD_LIMIT, PASSWD_WINDOW = 5, 600       # UI 4-F: 5 password-change attempts / 10 min per account

SESSION_COLOR = {"active": "warning", "pending_payment": "info", "closed": "success"}

REGISTER_LIMIT, REGISTER_WINDOW = 5, 600        # UI 3.4: 5 attempts / 10 min per IP
LOGIN_LIMIT, LOGIN_WINDOW = 5, 600              # 5 failed logins / 10 min per IP + username


class PortalView(LoginRequiredMixin):
    login_url = "portal_login"


class PortalHome(PortalView, TemplateView):
    """Customer portal home: own profile + own vehicles + entry to browsing (UI 3.5)."""
    template_name = "portal/home.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        customer = services.customer_of(self.request.user)
        ctx["customer"] = customer
        ctx["vehicles"] = customer.vehicles.all() if customer else []
        return ctx


class FacilitiesView(PortalView, TemplateView):
    """Public catalog: active facilities with availability counts (no customer data)."""
    template_name = "portal/facilities.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["facilities"] = services.list_facilities()
        return ctx


class FacilityDetailView(PortalView, TemplateView):
    """One facility: occupancy/availability per level + pricing snapshot + server-computed cost estimate."""
    template_name = "portal/facility.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        detail = services.facility_detail(self.kwargs["pk"])
        raw = self.request.GET.get("hours", "2")
        hours = int(raw) if raw.isdigit() and int(raw) in services.ESTIMATE_HOURS else 2
        ctx.update(detail)
        ctx.update(hours=hours, hours_choices=services.ESTIMATE_HOURS,
                   estimate=services.estimate(detail["rule"], hours) if detail["rule"] else None)
        return ctx


class RegisterView(FormView):
    template_name = "portal/register.html"
    form_class = CustomerRegisterForm

    def post(self, request, *a, **kw):
        key = "portal-register:" + services.client_ip(request)
        if services.throttled(key, limit=REGISTER_LIMIT):
            logger.warning("portal register throttled ip=%s", services.client_ip(request))   # scalars only
            form = self.get_form()
            form.add_error(None, _("محاولات كثيرة من هذا الجهاز. انتظر قليلًا ثم أعد المحاولة."))
            return self.render_to_response(self.get_context_data(form=form))
        services.throttle(key, limit=REGISTER_LIMIT, period=REGISTER_WINDOW)
        return super().post(request, *a, **kw)

    def form_valid(self, form):
        d = form.cleaned_data
        user, _customer, _vehicle = services.register_customer(
            username=d["username"], password=d["password1"], full_name=d["full_name"], phone=d["phone"],
            email=d.get("email") or "", plate=d["plate_number"], vehicle_type=d["vehicle_type"])
        login(self.request, user)          # sign the new customer straight in
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy("portal_home")


class PortalLoginView(LoginView):
    template_name = "portal/login.html"

    def login_key(self, request):
        return "portal-login:%s:%s" % (services.client_ip(request), request.POST.get("username", ""))

    def post(self, request, *a, **kw):
        if services.throttled(self.login_key(request), limit=LOGIN_LIMIT):
            logger.warning("portal login throttled ip=%s user=%s",
                           services.client_ip(request), request.POST.get("username", ""))
            messages.error(request, _("محاولات دخول كثيرة. انتظر عشر دقائق ثم أعد المحاولة."))
            return self.render_to_response(self.get_context_data(form=self.get_form()))
        return super().post(request, *a, **kw)

    def form_invalid(self, form):
        services.throttle(self.login_key(self.request), limit=LOGIN_LIMIT, period=LOGIN_WINDOW)   # count the failed login
        return super().form_invalid(form)

    def get_success_url(self):
        # get_redirect_url() validates the next parameter (host check) — raw next would allow open redirects
        return self.get_redirect_url() or reverse_lazy("portal_home")


class PortalLogoutView(LogoutView):
    next_page = "portal_login"


class MyReservationsView(PortalView, TemplateView):
    """UI 4-B: the customer's own reservations, grouped upcoming / active / past (cancel lives in its own POST view)."""
    template_name = "portal/reservations.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        customer = services.customer_of(self.request.user)
        groups = {"upcoming": [], "active": [], "past": []}
        if customer:
            for r in services.my_reservations(customer):
                phase = r.phase()
                item = {"r": r, "phase": phase, "label": PHASE_LABEL[phase], "color": PHASE_COLOR[phase],
                        "can_cancel": phase in ("upcoming", "active")}
                groups["past" if phase in ("completed", "cancelled", "expired") else phase].append(item)
        ctx["sections"] = [(label, groups[key]) for key, label in GROUP_TITLES]
        return ctx


class MyProfileView(PortalView, TemplateView):
    """UI 4-E: edit own profile + manage own vehicles. Two POST targets on one page, told apart by the
    submit button name; everything is scoped through customer_of(request.user)."""
    template_name = "portal/profile.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        customer = services.customer_of(self.request.user)
        ctx["customer"] = customer
        if customer and "profile_form" not in kw:
            ctx["profile_form"] = CustomerProfileForm(instance=customer)
        if "vehicle_form" not in kw:
            ctx["vehicle_form"] = PortalVehicleForm()
        if customer and "vehicles" not in kw:
            ctx["vehicles"] = customer.vehicles.all()
        return ctx

    def post(self, request, *a, **kw):
        customer = services.customer_of(request.user)
        if customer is None:                       # staff account: no customer record to edit
            messages.error(request, _("لا يوجد ملف عميل مرتبط بهذا الحساب."))
            return redirect("portal_profile")
        if "submit_vehicle" in request.POST:
            form = PortalVehicleForm(request.POST)
            if form.is_valid():
                services.add_vehicle(customer, form.cleaned_data["plate_number"],
                                     form.cleaned_data["vehicle_type"])
                messages.success(request, _("تمت إضافة السيارة."))
                return redirect("portal_profile")
            return self.render_to_response(self.get_context_data(vehicle_form=form))
        form = CustomerProfileForm(request.POST, instance=customer)
        if form.is_valid():
            form.save()
            messages.success(request, _("تم حفظ الملف الشخصي."))
            return redirect("portal_profile")
        return self.render_to_response(self.get_context_data(profile_form=form))


class MyPasswordChangeView(PortalView, PasswordChangeView):
    """UI 4-E: Django's own password change (old-password check + policy validation + session update),
    skinned with the portal shell."""
    template_name = "portal/password.html"
    success_url = reverse_lazy("portal_home")

    def post(self, request, *a, **kw):
        # throttle the old-password guessing surface: an attacker with a live session gets 5 tries / 10 min
        key = "portal-passwd:%s" % request.user.pk
        if services.throttled(key, limit=PASSWD_LIMIT):
            logger.warning("portal password change throttled user_pk=%s", request.user.pk)
            form = self.get_form()
            form.add_error(None, _("محاولات كثيرة. انتظر عشر دقائق ثم أعد المحاولة."))
            return self.render_to_response(self.get_context_data(form=form))
        services.throttle(key, limit=PASSWD_LIMIT, period=PASSWD_WINDOW)
        return super().post(request, *a, **kw)

    def form_valid(self, form):
        messages.success(self.request, _("تم تغيير كلمة المرور."))
        return super().form_valid(form)


class MySessionsView(PortalView, TemplateView):
    """UI 4-D: the customer's own parking sessions (read-only, strictly scoped via my_sessions)."""
    template_name = "portal/sessions.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        customer = services.customer_of(self.request.user)
        ctx["rows"] = ([{"s": s, "color": SESSION_COLOR[s.status]} for s in services.my_sessions(customer)]
                       if customer else [])
        return ctx


class MyInvoicesView(PortalView, TemplateView):
    """UI 4-D: the customer's own invoices with their payments (read-only, via my_invoices)."""
    template_name = "portal/invoices.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        customer = services.customer_of(self.request.user)
        ctx["invoices"] = services.my_invoices(customer) if customer else []
        return ctx


class MyReservationCreateView(PortalView, FormView):
    """UI 4-C: book a space for one of the customer's own vehicles. All business rules (window, duration,
    overlap, occupancy, vehicle ownership) live in create_reservation — this view only binds the form,
    previews the fee, throttles, and calls the service."""
    template_name = "portal/reservation_form.html"
    form_class = PortalReservationForm

    def get_form_kwargs(self):
        kw = super().get_form_kwargs()
        kw["customer"] = services.customer_of(self.request.user)
        if self.request.method == "GET" and ("preview" in self.request.GET or "update" in self.request.GET):
            kw["data"] = self.request.GET          # bind the GET to refresh the cascade / preview the fee
        return kw

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        customer = services.customer_of(self.request.user)
        ctx["has_vehicles"] = bool(customer and customer.vehicles.exists())
        form = ctx["form"]
        ctx["preview_requested"] = "preview" in self.request.GET
        ctx["estimate"] = None
        if ctx["preview_requested"] and form.is_valid():
            d = form.cleaned_data
            ctx["estimate"] = services.reservation_estimate(d["parking_space"], d["start_time"], d["end_time"])
        return ctx

    def post(self, request, *a, **kw):
        key = "portal-book:%s" % request.user.pk
        if services.throttled(key, limit=BOOK_LIMIT):
            form = self.get_form()
            form.add_error(None, _("محاولات حجز كثيرة. انتظر عشر دقائق ثم أعد المحاولة."))
            return self.render_to_response(self.get_context_data(form=form))
        services.throttle(key, limit=BOOK_LIMIT, period=BOOK_WINDOW)
        return super().post(request, *a, **kw)

    def form_valid(self, form):
        d = form.cleaned_data
        customer = services.customer_of(self.request.user)
        if customer is None:                       # staff account: nothing to book against (defensive; the form offers no vehicles)
            form.add_error(None, _("لا يوجد ملف عميل مرتبط بهذا الحساب."))
            return self.render_to_response(self.get_context_data(form=form))
        try:
            create_reservation(self.request.user, customer,
                               d["vehicle"], d["parking_space"], d["start_time"], d["end_time"])
        except ValidationError as e:
            form.add_error(None, " ".join(e.messages))   # overlap / occupied / bad window — from the service
            return self.render_to_response(self.get_context_data(form=form))
        messages.success(self.request, _("تم إنشاء الحجز."))
        return redirect("portal_reservations")


class MyReservationCancelView(PortalView, View):
    """UI 4-B: POST-only cancel of the customer's OWN reservation. Ownership is enforced in the
    lookup itself (customer=None for staff accounts matches nothing), so tampering the pk is a 404."""
    http_method_names = ["post"]

    def post(self, request, pk):
        customer = services.customer_of(request.user)
        res = get_object_or_404(Reservation, pk=pk, customer=customer)
        try:
            cancel_reservation(request.user, res)
            messages.success(request, _("تم إلغاء الحجز."))
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        return redirect("portal_reservations")
