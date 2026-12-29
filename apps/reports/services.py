"""Report builders (Phase 6). Each returns {"headers", "rows", "totals", "truncated"}.
Money is Decimal; USD comes from the per-payment snapshot (falls back to the current rate when missing).
The same function feeds the HTML page, print view and CSV export, so exports always match the filters."""
from collections import namedtuple
from datetime import timedelta
from decimal import Decimal

from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Sum
from django.db.models.functions import Coalesce, TruncDate, TruncMonth, TruncWeek
from django.utils.translation import gettext_lazy as _

from apps.core.ui import dt, duration, money_text
from apps.currency.services import syp_to_usd
from apps.parking.models import ParkingFacility, ParkingSpace
from apps.parksessions.models import ParkingSession
from apps.payments.models import Payment
from apps.reservations.models import Reservation

ZERO = Decimal("0")
HTML_LIMIT = 1000
FAC = "parking_space__parking_zone__parking_level__parking_facility"


def _limit(f):
    return f.get("_limit", HTML_LIMIT)


def _take(qs, f):
    """(list, truncated) honoring the page limit; exports pass _limit=None for the full data set."""
    lim = _limit(f)
    if lim is None:
        return list(qs), False
    rows = list(qs[: lim + 1])
    return rows[:lim], len(rows) > lim


def _result(headers, rows, totals=None, truncated=False):
    return {"headers": headers, "rows": rows, "totals": totals, "truncated": truncated}


def _paid(f, field="paid_at"):
    qs = Payment.objects.filter(status=Payment.Status.COMPLETED)
    if f.get("date_from"):
        qs = qs.filter(**{f"{field}__date__gte": f["date_from"]})
    if f.get("date_to"):
        qs = qs.filter(**{f"{field}__date__lte": f["date_to"]})
    if f.get("facility"):
        qs = qs.filter(**{f"parking_session__{FAC}": f["facility"]})
    return qs


def _usd_for(syp, usd_sum, n, n_usd):
    return usd_sum if (n and n == n_usd and usd_sum is not None) else syp_to_usd(syp)


def _grouped(qs, trunc, label):
    data = qs.annotate(k=trunc).values("k").annotate(n=Count("id"), s=Sum("amount"), u=Sum("amount_usd"),
                                                      nu=Count("amount_usd")).order_by("k")
    rows, t_syp, t_n, usd_parts, all_usd = [], ZERO, 0, ZERO, True
    for r in data:
        usd = _usd_for(r["s"], r["u"], r["n"], r["nu"])
        rows.append([label(r["k"]), r["n"], money_text(r["s"], usd=usd)])
        t_syp += r["s"]; t_n += r["n"]
        if usd is None:
            all_usd = False
        else:
            usd_parts += usd
    return rows, [_("الإجمالي"), t_n, money_text(t_syp, usd=usd_parts if all_usd else None)]


# ------------------------------------------------------------------ revenue
def daily_revenue(f):
    rows, tot = _grouped(_paid(f), TruncDate("paid_at"), lambda d: d)
    return _result([_("اليوم"), _("عدد الدفعات"), _("الإيراد")], rows, tot)


def weekly_revenue(f):
    rows, tot = _grouped(_paid(f), TruncWeek("paid_at"), lambda d: f"{d:%Y-%m-%d} (ISO {d.isocalendar()[1]})")
    return _result([_("بداية الأسبوع (الاثنين)"), _("عدد الدفعات"), _("الإيراد")], rows, tot)


def monthly_revenue(f):
    rows, tot = _grouped(_paid(f), TruncMonth("paid_at"), lambda d: d.strftime("%Y-%m"))
    return _result([_("الشهر"), _("عدد الدفعات"), _("الإيراد")], rows, tot)


def revenue_range(f):
    agg = _paid(f).aggregate(n=Count("id"), s=Sum("amount"), u=Sum("amount_usd"), nu=Count("amount_usd"))
    n, syp = agg["n"], agg["s"] or ZERO
    usd = _usd_for(syp, agg["u"], n, agg["nu"]) if n else ZERO
    avg = (syp / n) if n else ZERO
    period = f"{f.get('date_from') or '…'} → {f.get('date_to') or '…'}"
    return _result([_("الفترة"), _("عدد الدفعات"), _("إجمالي الإيراد"), _("متوسط الدفعة")],
                   [[period, n, money_text(syp, usd=usd), money_text(avg)]])


# ------------------------------------------------------------------ parking
def occupancy(f):
    facilities = ParkingFacility.objects.all()
    if f.get("facility"):
        facilities = facilities.filter(pk=f["facility"].pk)
    rows, grand = [], {s: 0 for s in ParkingSpace.Status.values}
    for fac in facilities:
        sp = ParkingSpace.objects.filter(parking_zone__parking_level__parking_facility=fac, is_active=True)
        total = sp.count()
        c = {s: sp.filter(status=s).count() for s in ParkingSpace.Status.values}
        for s in c:
            grand[s] += c[s]
        pct = f"{round(100 * c['occupied'] / total)}%" if total else "—"
        rows.append([fac.name, total, c["available"], c["occupied"], c["reserved"], c["maintenance"], pct])
    g_total = sum(grand.values())
    tot = [_("الإجمالي"), g_total, grand["available"], grand["occupied"], grand["reserved"], grand["maintenance"],
           f"{round(100 * grand['occupied'] / g_total)}%" if g_total else "—"]
    return _result([_("الموقف"), _("الإجمالي"), _("متاح"), _("مشغول"), _("محجوز"), _("صيانة"), _("الإشغال")], rows, tot)


def current_vehicles(f):
    qs = ParkingSession.objects.filter(status__in=ParkingSession.OPEN).select_related(
        "vehicle__customer", "parking_space__parking_zone__parking_level__parking_facility")
    if f.get("facility"):
        qs = qs.filter(**{FAC: f["facility"]})
    items, trunc = _take(qs, f)
    rows = [[s.vehicle.plate_number, s.vehicle.customer.full_name, str(s.parking_space), dt(s.entry_time),
             duration(s.entry_time), s.get_status_display()] for s in items]
    return _result([_("اللوحة"), _("العميل"), _("المكان"), _("الدخول"), _("المدة حتى الآن"), _("الحالة")], rows,
                   [_("الإجمالي"), len(rows), "", "", "", ""], trunc)


# ------------------------------------------------------------------ sessions
def _sessions_qs(f):
    qs = ParkingSession.objects.select_related("vehicle__customer", "parking_space__parking_zone__parking_level__parking_facility")
    if f.get("date_from"):
        qs = qs.filter(entry_time__date__gte=f["date_from"])
    if f.get("date_to"):
        qs = qs.filter(entry_time__date__lte=f["date_to"])
    if f.get("status"):
        qs = qs.filter(status=f["status"])
    if f.get("facility"):
        qs = qs.filter(**{FAC: f["facility"]})
    return qs


def sessions_report(f):
    items, trunc = _take(_sessions_qs(f), f)
    rows, total = [], ZERO
    for s in items:
        rows.append([s.pk, s.vehicle.plate_number, s.vehicle.customer.full_name, str(s.parking_space), dt(s.entry_time),
                     dt(s.exit_time), duration(s.entry_time, s.exit_time), money_text(s.calculated_fee), s.get_status_display()])
        total += s.calculated_fee or 0
    return _result([_("#"), _("اللوحة"), _("العميل"), _("المكان"), _("الدخول"), _("الخروج"), _("المدة"), _("الرسوم"), _("الحالة")],
                   rows, [_("الإجمالي"), len(rows), "", "", "", "", "", money_text(total), ""], trunc)


def sessions_summary(f):
    qs = _sessions_qs(f)
    total = qs.count()
    closed = qs.filter(status=ParkingSession.Status.CLOSED).count()
    pending = qs.filter(status=ParkingSession.Status.PENDING_PAYMENT).count()
    active = qs.filter(status=ParkingSession.Status.ACTIVE).count()
    avg = qs.filter(exit_time__isnull=False).aggregate(
        a=Avg(ExpressionWrapper(F("exit_time") - F("entry_time"), output_field=DurationField())))["a"]
    avg_txt = "—"
    if avg is not None:
        mins = int(avg.total_seconds() // 60)
        avg_txt = _("%(h)d س %(m)d د") % {"h": mins // 60, "m": mins % 60}
    rows = [[_("إجمالي الجلسات"), total], [_("الجلسات المكتملة (مغلقة)"), closed], [_("الجلسات النشطة"), active],
            [_("جلسات بانتظار الدفع"), pending], [_("متوسط مدة الوقوف (للجلسات التي خرجت)"), avg_txt]]
    return _result([_("المؤشر"), _("القيمة")], rows)


# ------------------------------------------------------------------ payments
def _payments_qs(f):
    # the payment date is paid_at (falls back to created_at for pending/failed payments that were never paid)
    qs = Payment.objects.select_related("parking_session__vehicle").annotate(when=Coalesce("paid_at", "created_at"))
    if f.get("date_from"):
        qs = qs.filter(when__date__gte=f["date_from"])
    if f.get("date_to"):
        qs = qs.filter(when__date__lte=f["date_to"])
    if f.get("status"):
        qs = qs.filter(status=f["status"])
    if f.get("facility"):
        qs = qs.filter(**{f"parking_session__{FAC}": f["facility"]})
    return qs


def payments_report(f):
    items, trunc = _take(_payments_qs(f), f)
    rows, total, total_usd = [], ZERO, ZERO
    for p in items:
        rows.append([p.reference_number, p.parking_session.vehicle.plate_number, money_text(p.amount, usd=p.amount_usd),
                     p.get_payment_method_display(), p.get_status_display(), dt(p.paid_at)])
        if p.status == Payment.Status.COMPLETED:
            total += p.amount
            total_usd += p.amount_usd if p.amount_usd is not None else (syp_to_usd(p.amount) or ZERO)
    return _result([_("المرجع"), _("اللوحة"), _("المبلغ"), _("الطريقة"), _("الحالة"), _("الوقت")], rows,
                   [_("إجمالي المكتمل"), "", money_text(total, usd=total_usd), "", "", ""], trunc)


def payments_summary(f):
    qs = _payments_qs(f)
    rows = []
    for status, label in Payment.Status.choices:
        agg = qs.filter(status=status).aggregate(n=Count("id"), s=Sum("amount"), u=Sum("amount_usd"), nu=Count("amount_usd"))
        syp = agg["s"] or ZERO
        rows.append([label, agg["n"], money_text(syp, usd=_usd_for(syp, agg["u"], agg["n"], agg["nu"]) if agg["n"] else ZERO)])
    cash = qs.filter(status=Payment.Status.COMPLETED, payment_method=Payment.Method.CASH).aggregate(
        s=Sum("amount"), u=Sum("amount_usd"), n=Count("id"), nu=Count("amount_usd"))
    cash_syp = cash["s"] or ZERO
    cash_usd = _usd_for(cash_syp, cash["u"], cash["n"], cash["nu"]) if cash["n"] else ZERO
    return _result([_("الحالة"), _("العدد"), _("المبلغ")], rows, [_("إجمالي الإيراد النقدي"), cash["n"], money_text(cash_syp, usd=cash_usd)])


# ------------------------------------------------------------------ reservations
def reservations_report(f):
    qs = Reservation.objects.select_related("customer", "vehicle", "parking_space")
    if f.get("date_from"):
        qs = qs.filter(start_time__date__gte=f["date_from"])
    if f.get("date_to"):
        qs = qs.filter(start_time__date__lte=f["date_to"])
    if f.get("status"):
        qs = qs.filter(status=f["status"])
    if f.get("facility"):
        qs = qs.filter(**{f"parking_space__parking_zone__parking_level__parking_facility": f["facility"]})
    items, trunc = _take(qs, f)
    rows = [[r.pk, r.customer.full_name, r.vehicle.plate_number, str(r.parking_space), dt(r.start_time), dt(r.end_time),
             r.get_status_display()] for r in items]
    return _result([_("#"), _("العميل"), _("السيارة"), _("المكان"), _("البداية"), _("النهاية"), _("الحالة")], rows,
                   [_("الإجمالي"), len(rows), "", "", "", "", ""], trunc)


Report = namedtuple("Report", "title fn uses choices group")
GROUPS = [("revenue", _("تقارير الإيرادات")), ("parking", _("تقارير المواقف")), ("sessions", _("تقارير الجلسات")),
          ("payments", _("تقارير المدفوعات")), ("reservations", _("تقارير الحجوزات"))]
D, DF, DFS = {"dates"}, {"dates", "facility"}, {"dates", "facility", "status"}
REPORTS = {
    "daily-revenue": Report(_("الإيرادات اليومية"), daily_revenue, DF, None, "revenue"),
    "weekly-revenue": Report(_("الإيرادات الأسبوعية"), weekly_revenue, DF, None, "revenue"),
    "monthly-revenue": Report(_("الإيرادات الشهرية"), monthly_revenue, DF, None, "revenue"),
    "revenue-range": Report(_("إيرادات فترة مخصصة"), revenue_range, DF, None, "revenue"),
    "occupancy": Report(_("إشغال الأماكن"), occupancy, {"facility"}, None, "parking"),
    "current-vehicles": Report(_("السيارات الموجودة حاليًا"), current_vehicles, {"facility"}, None, "parking"),
    "sessions-summary": Report(_("ملخص الجلسات"), sessions_summary, DF, None, "sessions"),
    "sessions": Report(_("تقرير الجلسات"), sessions_report, DFS, ParkingSession.Status.choices, "sessions"),
    "payments-summary": Report(_("ملخص المدفوعات والإيراد النقدي"), payments_summary, DF, None, "payments"),
    "payments": Report(_("تقرير المدفوعات"), payments_report, DFS, Payment.Status.choices, "payments"),
    "reservations": Report(_("تقرير الحجوزات"), reservations_report, DFS, Reservation.Status.choices, "reservations"),
}
