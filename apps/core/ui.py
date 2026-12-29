"""Small presentation helpers shared by views (no business logic here)."""
from decimal import Decimal

from django.utils.translation import gettext as _
from django.utils import timezone
from django.utils.html import format_html

STATUS_COLORS = {
    "available": "success", "occupied": "danger", "reserved": "warning", "maintenance": "secondary",
    "active": "success", "pending_payment": "warning", "closed": "secondary",
    "pending": "warning", "completed": "success", "failed": "danger", "refunded": "info",
    "cancelled": "secondary",
}


def badge(text, color="secondary"):
    return format_html('<span class="pill pill-{}">{}</span>', color, text)


def status_badge(obj, field="status"):
    return badge(getattr(obj, f"get_{field}_display")(), STATUS_COLORS.get(getattr(obj, field), "secondary"))


def _num(value, places=None):
    value = Decimal(value)
    if places is None:
        places = 0 if value == value.to_integral_value() else 2
    return f"{value:,.{places}f}"


def money_parts(value, usd=None, rate=None):
    """(syp_text, usd_text|None) with full currency names. USD uses `usd` if given (payment snapshot),
    else the explicit `rate`, else the current exchange rate."""
    from apps.currency.services import syp_to_usd
    syp_name, usd_name = _("ليرة سورية"), _("دولار أمريكي")
    syp = f"{_num(value)} {syp_name}"
    if usd is None:
        usd = syp_to_usd(value, rate)
    return syp, (f"{_num(usd, 2)} {usd_name}" if usd is not None else None)


def money(value, usd=None, rate=None):
    """HTML: SYP on the first line, USD equivalent on the second (both currencies shown everywhere)."""
    if value is None:
        return "—"
    syp, usd_text = money_parts(value, usd, rate)
    if usd_text is None:
        return format_html('<span class="money"><bdi class="money-syp">{}</bdi>'
                           '<small class="money-usd text-muted">{}</small></span>', syp, _("سعر الصرف غير محدد"))
    return format_html('<span class="money"><bdi class="money-syp">{}</bdi>'
                       '<small class="money-usd text-muted">≈ {}</small></span>', syp, usd_text)


def money_text(value, usd=None, rate=None):
    """Plain text for CSV / reports."""
    if value is None:
        return "—"
    syp, usd_text = money_parts(value, usd, rate)
    return f"{syp} / {usd_text}" if usd_text else syp


def dt(value):
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M") if value else "—"


def yesno(flag):
    return badge(_("نعم"), "success") if flag else badge(_("لا"), "secondary")


def val(value):
    return "—" if value in (None, "") else value


def join_html(*parts):
    """Concatenate HTML fragments keeping them safe (plain `str + SafeString` silently loses the safe flag)."""
    from django.utils.html import format_html_join
    return format_html_join(" ", "{}", ((p,) for p in parts if p))


def btn(label, url, css="outline-primary"):
    return format_html('<a class="btn btn-sm btn-{}" href="{}">{}</a> ', css, url, label)


def duration(start, end=None):
    end = end or timezone.now()
    mins = int((end - start).total_seconds() // 60)
    return _("%(h)d س %(m)d د") % {"h": mins // 60, "m": mins % 60}


def post_btn(request, label, url, css="outline-danger", confirm=_("هل أنت متأكد؟")):
    from django.middleware.csrf import get_token
    return format_html(
        '<form method="post" action="{}" class="d-inline" data-confirm="{}" data-confirm-style="{}">'
        '<input type="hidden" name="csrfmiddlewaretoken" value="{}"><button class="btn btn-sm btn-{}" type="submit">{}</button></form>',
        url, confirm, "danger" if "danger" in css else "primary", get_token(request), css, label)
