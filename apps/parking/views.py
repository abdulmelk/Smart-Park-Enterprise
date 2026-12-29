from django.utils.translation import gettext_lazy as _
from django.core.exceptions import ValidationError

from apps.core.ui import status_badge, yesno
from apps.core.views import FormPage, ListPage, ModelFormPage
from apps.core.models import AuditLog
from apps.core.services import audit

from . import forms
from .models import ParkingFacility, ParkingLevel, ParkingSpace, ParkingZone
from .services import refresh_reserved_spaces, set_space_status

MANAGE = "core.manage_parking"
BC = ((_("المواقف"), None),)


class FacilityList(ListPage):
    permission_required = MANAGE
    model = ParkingFacility
    title = _("المواقف")
    headers = (_("الاسم"), _("الرمز"), _("العنوان"), _("فعّال"))
    search_fields = ("name", "code", "address")
    create_url, create_perm = "facility_create", MANAGE
    row_actions = ((_("تعديل"), "facility_edit", "outline-primary", MANAGE),)

    def row(self, o):
        return [o.name, o.code, o.address or "—", yesno(o.is_active)]


class FacilityEdit(ModelFormPage):
    permission_required = MANAGE
    model = ParkingFacility
    form_class = forms.FacilityForm
    success_url_name = "facility_list"
    title = _("بيانات الموقف")

    def perform(self, form):
        obj = form.save()
        audit(self.request.user, AuditLog.Action.ADMIN_EDIT, obj, _("حفظ موقف %(code)s") % {"code": obj.code})


class LevelList(ListPage):
    permission_required = MANAGE
    model = ParkingLevel
    title = _("المستويات")
    headers = (_("الموقف"), _("الاسم"), _("رقم المستوى"))
    search_fields = ("name", "parking_facility__name")
    create_url, create_perm = "level_create", MANAGE
    row_actions = ((_("تعديل"), "level_edit", "outline-primary", MANAGE),)

    def base_queryset(self):
        return ParkingLevel.objects.select_related("parking_facility")

    def row(self, o):
        return [o.parking_facility, o.name, o.level_number]


class LevelEdit(ModelFormPage):
    permission_required = MANAGE
    model = ParkingLevel
    form_class = forms.LevelForm
    success_url_name = "level_list"
    title = _("بيانات المستوى")

    def perform(self, form):
        obj = form.save()
        audit(self.request.user, AuditLog.Action.ADMIN_EDIT, obj, _("حفظ مستوى %(name)s") % {"name": obj})


class ZoneList(ListPage):
    permission_required = MANAGE
    model = ParkingZone
    title = _("المناطق")
    headers = (_("المستوى"), _("الاسم"), _("الرمز"))
    search_fields = ("name", "code", "parking_level__name")
    create_url, create_perm = "zone_create", MANAGE
    row_actions = ((_("تعديل"), "zone_edit", "outline-primary", MANAGE),)

    def base_queryset(self):
        return ParkingZone.objects.select_related("parking_level__parking_facility")

    def row(self, o):
        return [o.parking_level, o.name, o.code]


class ZoneEdit(ModelFormPage):
    permission_required = MANAGE
    model = ParkingZone
    form_class = forms.ZoneForm
    success_url_name = "zone_list"
    title = _("بيانات المنطقة")

    def perform(self, form):
        obj = form.save()
        audit(self.request.user, AuditLog.Action.ADMIN_EDIT, obj, _("حفظ منطقة %(name)s") % {"name": obj})


class SpaceList(ListPage):
    permission_required = "core.view_spaces"
    model = ParkingSpace
    title = _("الأماكن")
    headers = (_("المكان"), _("الموقف"), _("المستوى"), _("النوع"), _("الحالة"), _("فعّال"))
    search_fields = ("space_number", "parking_zone__code")
    create_url, create_perm = "space_create", MANAGE
    row_actions = ((_("تعديل"), "space_edit", "outline-primary", MANAGE),)

    def get_filters(self):
        return [("status", _("الحالة"), ParkingSpace.Status.choices),
                ("facility", _("الموقف"), [(f.pk, f.name) for f in ParkingFacility.objects.all()])]

    def base_queryset(self):
        refresh_reserved_spaces()
        return ParkingSpace.objects.select_related("parking_zone__parking_level__parking_facility")

    def apply_filters(self, qs):
        g = self.request.GET
        if g.get("status"):
            qs = qs.filter(status=g["status"])
        if g.get("facility", "").isdigit():
            qs = qs.filter(parking_zone__parking_level__parking_facility_id=g["facility"])
        return qs

    def row(self, o):
        z = o.parking_zone
        return [str(o), z.parking_level.parking_facility, z.parking_level.name, o.get_space_type_display(),
                status_badge(o), yesno(o.is_active)]


class SpaceEdit(ModelFormPage):
    permission_required = MANAGE
    model = ParkingSpace
    form_class = forms.SpaceForm
    success_url_name = "space_list"
    title = _("بيانات المكان")

    def perform(self, form):
        user, obj = self.request.user, form.instance
        new_status = form.cleaned_data["status"]
        if obj.pk and "status" in form.changed_data:
            form.instance.status = obj.__class__.objects.get(pk=obj.pk).status   # keep DB value; service changes it
            form.save()
            set_space_status(user, obj, new_status)
        else:
            form.save()
            audit(user, AuditLog.Action.ADMIN_EDIT, form.instance, _("حفظ مكان %(space)s") % {"space": form.instance})


# ---------------------------------------------------------------- visual parking map (Phase 6)
from django.http import Http404, JsonResponse  # noqa: E402
from django.views import View  # noqa: E402
from django.views.generic import TemplateView  # noqa: E402

from apps.core.views import PermMixin  # noqa: E402
from .services import build_parking_map, space_detail  # noqa: E402


class ParkingMapView(PermMixin, TemplateView):
    permission_required = "core.view_spaces"
    template_name = "parking/map.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        fid = self.request.GET.get("facility", "")
        data = build_parking_map(int(fid) if fid.isdigit() else None)
        ctx.update(map_facilities=data["facilities"], totals=data["totals"], total=data["total"],
                   facilities=ParkingFacility.objects.filter(is_active=True), selected=fid,
                   breadcrumbs=((_("خريطة المواقف"), None),))
        return ctx


class SpaceInfoView(PermMixin, View):
    """JSON for the side panel; real data, same permission as the map."""
    permission_required = "core.view_spaces"

    def get(self, request, pk):
        try:
            space = ParkingSpace.objects.get(pk=pk)
        except ParkingSpace.DoesNotExist:
            raise Http404
        title, status, rows, actions = space_detail(space, request.user)
        return JsonResponse({"title": title, "status": status, "rows": [[str(a), str(b)] for a, b in rows],
                             "actions": [{"label": str(a["label"]), "url": a["url"], "css": a["css"]} for a in actions]})
