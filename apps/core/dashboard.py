"""Dashboard data (Phase 6): everything comes from the database and respects period / facility filters."""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.currency.services import get_current_rate, syp_to_usd
from apps.parking.models import ParkingFacility, ParkingSpace
from apps.parking.services import refresh_reserved_spaces
from apps.parksessions.models import ParkingSession
from apps.payments.models import Payment

from .models import AuditLog
from .ui import money

ZERO = Decimal("0")
MAX_RANGE_DAYS = 366
PERIODS = [("7d", _("آخر 7 أيام")), ("30d", _("آخر 30 يومًا")), ("90d", _("آخر 90 يومًا")),
           ("month", _("هذا الشهر")), ("year", _("هذه السنة")), ("custom", _("فترة مخصصة"))]
RECENT_ACTIONS = ["ENTRY", "EXIT", "PAYMENT", "RES_CREATE", "RES_CANCEL", "RES_UPDATE", "RES_CONVERT", "PRICING",
                  "SPACE_STATUS"]
ACTION_ICONS = {"ENTRY": "bi-box-arrow-in-right", "EXIT": "bi-box-arrow-right", "PAYMENT": "bi-cash-coin",
                "RES_CREATE": "bi-calendar-plus", "RES_CANCEL": "bi-calendar-x", "RES_UPDATE": "bi-calendar2-event",
                "RES_CONVERT": "bi-arrow-repeat", "PRICING": "bi-tag", "SPACE_STATUS": "bi-grid-3x3-gap"}


def resolve_period(params, today=None):
    """Returns (key, date_from, date_to). Invalid input falls back to the last 30 days."""
    today = today or timezone.localdate()
    key = params.get("period") or "30d"
    if key == "custom":
        try:
            d_from, d_to = date.fromisoformat(params.get("date_from", "")), date.fromisoformat(params.get("date_to", ""))
            if d_from <= d_to and (d_to - d_from).days < MAX_RANGE_DAYS:
                return "custom", d_from, d_to
        except ValueError:
            pass
        key = "30d"
    ranges = {"7d": today - timedelta(days=6), "30d": today - timedelta(days=29), "90d": today - timedelta(days=89),
              "month": today.replace(day=1), "year": today.replace(month=1, day=1)}
    if key not in ranges:
        key = "30d"
    return key, ranges[key], today


def _paid(facility=None):
    qs = Payment.objects.filter(status=Payment.Status.COMPLETED)
    if facility:
        qs = qs.filter(parking_session__parking_space__parking_zone__parking_level__parking_facility=facility)
    return qs


def _usd(syp, usd_sum, n, n_usd):
    return usd_sum if (n and n == n_usd and usd_sum is not None) else syp_to_usd(syp)


def revenue_between(qs, d_from, d_to):
    """(SYP, USD, count) for completed payments with paid date in [d_from, d_to]."""
    agg = qs.filter(paid_at__date__gte=d_from, paid_at__date__lte=d_to).aggregate(
        s=Sum("amount"), u=Sum("amount_usd"), n=Count("id"), nu=Count("amount_usd"))
    syp = agg["s"] or ZERO
    return syp, _usd(syp, agg["u"], agg["n"], agg["nu"]) or ZERO, agg["n"]


def daily_series(qs, d_from, d_to):
    rows = {r["d"]: r for r in qs.filter(paid_at__date__gte=d_from, paid_at__date__lte=d_to)
            .annotate(d=TruncDate("paid_at")).values("d").annotate(s=Sum("amount"), u=Sum("amount_usd"),
                                                                    n=Count("id"), nu=Count("amount_usd"))}
    out, day = [], d_from
    while day <= d_to:
        r = rows.get(day)
        syp = r["s"] if r else ZERO
        usd = (_usd(syp, r["u"], r["n"], r["nu"]) or ZERO) if r else ZERO
        out.append((day, syp, usd))
        day += timedelta(days=1)
    return out


def monthly_series(qs, end_day, months=12):
    y, m = end_day.year, end_day.month
    first = []
    for _i in range(months):
        first.append(date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    first.reverse()
    rows = {r["m"].date() if hasattr(r["m"], "date") else r["m"]: r for r in
            qs.filter(paid_at__date__gte=first[0], paid_at__date__lte=end_day)
            .annotate(m=TruncMonth("paid_at")).values("m").annotate(s=Sum("amount"), u=Sum("amount_usd"),
                                                                    n=Count("id"), nu=Count("amount_usd"))}
    out = []
    for f in first:
        r = rows.get(f)
        syp = r["s"] if r else ZERO
        usd = (_usd(syp, r["u"], r["n"], r["nu"]) or ZERO) if r else ZERO
        out.append((f, syp, usd))
    return out


def dashboard_context(params, user, today=None):
    today = today or timezone.localdate()
    refresh_reserved_spaces()
    key, d_from, d_to = resolve_period(params, today)
    facility = None
    if (params.get("facility") or "").isdigit():
        facility = ParkingFacility.objects.filter(pk=int(params["facility"])).first()
    can_revenue = user.has_perm("core.view_reports") or user.has_perm("core.process_payment")

    S = ParkingSpace.Status
    spaces = ParkingSpace.objects.filter(is_active=True)
    sessions = ParkingSession.objects.all()
    if facility:
        spaces = spaces.filter(parking_zone__parking_level__parking_facility=facility)
        sessions = sessions.filter(parking_space__parking_zone__parking_level__parking_facility=facility)
    counts = {r["status"]: r["n"] for r in spaces.values("status").annotate(n=Count("id"))}
    total = sum(counts.values())
    occupied = counts.get(S.OCCUPIED, 0)
    active_sessions = sessions.filter(status__in=ParkingSession.OPEN).count()
    pending = sessions.filter(status=ParkingSession.Status.PENDING_PAYMENT).count()

    cards = [
        {"label": _("إجمالي الأماكن"), "value": total, "icon": "bi-grid-3x3-gap", "tone": "secondary"},
        {"label": _("الأماكن المتاحة"), "value": counts.get(S.AVAILABLE, 0), "icon": "bi-check2-circle", "tone": "success"},
        {"label": _("الأماكن المشغولة"), "value": occupied, "icon": "bi-p-square", "tone": "danger"},
        {"label": _("الأماكن المحجوزة"), "value": counts.get(S.RESERVED, 0), "icon": "bi-bookmark-check", "tone": "warning"},
        {"label": _("أماكن الصيانة"), "value": counts.get(S.MAINTENANCE, 0), "icon": "bi-tools", "tone": "secondary"},
        {"label": _("الجلسات النشطة"), "value": active_sessions, "icon": "bi-car-front", "tone": "info",
         "sub": _("بانتظار الدفع: %(n)s") % {"n": pending}},
    ]
    ctx = {"cards": cards, "can_revenue": can_revenue, "periods": PERIODS, "period": key, "date_from": d_from,
           "date_to": d_to, "facility": facility, "facilities": ParkingFacility.objects.filter(is_active=True),
           "total_spaces": total, "rate": get_current_rate()}

    # occupancy per facility (always real, current state)
    fac_rows = []
    for fac in ParkingFacility.objects.filter(is_active=True):
        if facility and fac.pk != facility.pk:
            continue
        sp = ParkingSpace.objects.filter(is_active=True, parking_zone__parking_level__parking_facility=fac)
        n_total = sp.count()
        n_occ = sp.filter(status=S.OCCUPIED).count()
        fac_rows.append((fac.name, n_total, n_occ, round(100 * n_occ / n_total) if n_total else 0))
    charts = {
        "lang": None,
        "occupancy": {"labels": [r[0] for r in fac_rows], "values": [r[3] for r in fac_rows],
                      "has_data": any(r[1] for r in fac_rows)},
        "distribution": {"labels": [str(_("متاح")), str(_("مشغول")), str(_("محجوز")), str(_("صيانة"))],
                         "values": [counts.get(S.AVAILABLE, 0), occupied, counts.get(S.RESERVED, 0),
                                    counts.get(S.MAINTENANCE, 0)], "has_data": total > 0},
    }
    ctx["occupancy_pct"] = round(100 * occupied / total) if total else 0

    if can_revenue:
        paid = _paid(facility)
        today_syp, today_usd, _n = revenue_between(paid, today, today)
        month_syp, month_usd, _n2 = revenue_between(paid, today.replace(day=1), today)
        period_syp, period_usd, period_n = revenue_between(paid, d_from, d_to)
        ctx["cards"] = [
            {"label": _("إيراد اليوم"), "value": money(today_syp, usd=today_usd), "icon": "bi-cash-stack", "tone": "success"},
            {"label": _("إيراد الشهر"), "value": money(month_syp, usd=month_usd), "icon": "bi-calendar3", "tone": "success"},
        ] + cards
        daily = daily_series(paid, d_from, d_to)
        monthly = monthly_series(paid, d_to)
        charts["daily"] = {"labels": [d.isoformat() for d, _s, _u in daily], "values": [str(s) for _d, s, _u in daily],
                           "usd": [str(u) for _d, _s, u in daily], "has_data": period_n > 0}
        charts["monthly"] = {"labels": [d.isoformat() for d, _s, _u in monthly], "values": [str(s) for _d, s, _u in monthly],
                             "usd": [str(u) for _d, _s, u in monthly], "has_data": any(s for _d, s, _u in monthly)}
        ctx["period_revenue"] = money(period_syp, usd=period_usd)
        ctx["period_payments"] = period_n

    recent = AuditLog.objects.filter(action__in=RECENT_ACTIONS).select_related("user")[:10]
    ctx["recent"] = [(a, ACTION_ICONS.get(a.action, "bi-dot")) for a in recent]
    ctx["charts"] = charts
    return ctx
