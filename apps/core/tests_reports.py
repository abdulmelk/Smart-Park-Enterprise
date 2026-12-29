import csv
import io
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.currency.services import set_rate
from apps.parksessions import services as sess
from apps.payments import services as pay
from apps.payments.models import Payment
from apps.reports import services as rs
from apps.reports.views import csv_safe


class ReportBase(TestCase):
    def setUp(self):
        self.admin = make_user("Admin"); set_rate(self.admin, "13000")
        self.f, self.zone = make_facility()
        self.now = timezone.now()
        self.n = 0

    def paid(self, days_ago=0, minutes=130, amount=None, zone=None, plate=None, customer_name=None):
        self.n += 1
        v = make_vehicle(plate=plate or f"RPT{self.n}")
        if customer_name:
            v.customer.full_name = customer_name; v.customer.save()
        sp = make_space(zone or self.zone, f"R{self.n}")
        t0 = self.now - timedelta(days=days_ago, minutes=minutes)
        s = sess.register_entry(self.admin, v, sp, t0)
        t1 = t0 + timedelta(minutes=minutes)
        return s, pay.pay_and_close(self.admin, s, amount if amount is not None else sess.preview_fee(s, t1), now=t1)[0]

    def rows(self, slug, **f):
        return rs.REPORTS[slug].fn(f)


class RevenueReportTests(ReportBase):
    def test_weekly_groups_by_iso_week_with_totals_and_usd(self):
        self.paid(0); self.paid(1); self.paid(9)
        data = self.rows("weekly-revenue")
        self.assertGreaterEqual(len(data["rows"]), 2)
        self.assertEqual(data["totals"][1], 3)
        self.assertIn("90,000", data["totals"][2]); self.assertIn("6.93", data["totals"][2])   # sum of per-payment snapshots (3 x 2.31)
        self.assertTrue(all("ISO" in r[0] for r in data["rows"]))

    def test_daily_monthly_and_range_summary(self):
        self.paid(0); self.paid(0, amount="30000"); self.paid(2)
        today = timezone.localdate()
        daily = self.rows("daily-revenue")
        self.assertEqual(sum(r[1] for r in daily["rows"]), 3)
        monthly = self.rows("monthly-revenue"); self.assertEqual(monthly["totals"][1], 3)
        rng = self.rows("revenue-range", date_from=today - timedelta(days=1), date_to=today)
        self.assertEqual(rng["rows"][0][1], 2); self.assertIn("60,000", rng["rows"][0][2]); self.assertIn("30,000", rng["rows"][0][3])
        none = self.rows("revenue-range", date_from=today + timedelta(days=5), date_to=today + timedelta(days=6))
        self.assertEqual(none["rows"][0][1], 0)

    def test_facility_filter(self):
        f2, z2 = make_facility()
        self.paid(0); self.paid(0, zone=z2)
        self.assertEqual(self.rows("daily-revenue", facility=self.f)["totals"][1], 1)
        self.assertEqual(self.rows("daily-revenue")["totals"][1], 2)


class ParkingSessionPaymentReportTests(ReportBase):
    def test_occupancy_totals(self):
        sess.register_entry(self.admin, make_vehicle(), make_space(self.zone, "O1"), self.now)
        d = self.rows("occupancy")
        self.assertEqual(d["totals"][1:], [1, 0, 1, 0, 0, "100%"])

    def test_sessions_summary_counts_and_average_duration(self):
        self.paid(0, minutes=60); self.paid(0, minutes=120)
        sess.register_entry(self.admin, make_vehicle(), make_space(self.zone, "A1"), self.now)
        s2 = sess.register_entry(self.admin, make_vehicle(), make_space(self.zone, "A2"), self.now - timedelta(minutes=90))
        sess.request_exit(self.admin, s2, self.now)
        d = {str(r[0]): r[1] for r in self.rows("sessions-summary")["rows"]}
        self.assertEqual((d["إجمالي الجلسات"], d["الجلسات المكتملة (مغلقة)"], d["الجلسات النشطة"], d["جلسات بانتظار الدفع"]), (4, 2, 1, 1))
        self.assertRegex(d["متوسط مدة الوقوف (للجلسات التي خرجت)"], r"^1 س \d+ د$")

    def test_payments_summary_completed_failed_and_cash_total(self):
        s, p = self.paid(0, amount="30000")
        self.paid(0, amount="20000", minutes=70)
        failed_session = sess.register_entry(self.admin, make_vehicle(), make_space(self.zone, "F1"), self.now)
        Payment.objects.create(parking_session=failed_session, amount=Decimal("5000"), status=Payment.Status.FAILED,
                               reference_number="PAY-FAILED-1", created_by=self.admin)
        d = self.rows("payments-summary")
        by = {str(r[0]): r for r in d["rows"]}
        self.assertEqual((by["مكتملة"][1], by["فاشلة"][1]), (2, 1))
        self.assertEqual(d["totals"][1], 2); self.assertIn("50,000", d["totals"][2]); self.assertIn("3.85", d["totals"][2])
        self.assertIn("5,000", by["فاشلة"][2])

    def test_detail_reports_render_rows(self):
        self.paid(0, plate="ZZ9")
        self.assertTrue(any("ZZ9" in str(c) for r in self.rows("sessions")["rows"] for c in r))
        self.assertTrue(any("ZZ9" in str(c) for r in self.rows("payments")["rows"] for c in r))


class ExportTests(ReportBase):
    def csv(self, slug, **params):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("report", args=[slug]), dict(params, export="csv"))
        return r, list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")))) if r.status_code == 200 else None

    def test_filters_are_applied_before_export(self):
        f2, z2 = make_facility()
        self.paid(0, plate="INF1"); self.paid(0, plate="OTHER1", zone=z2); self.paid(20, plate="OLD1")
        today = timezone.localdate()
        r, rows = self.csv("sessions", facility=self.f.pk, date_from=today - timedelta(days=2), date_to=today)
        text = "\n".join(",".join(x) for x in rows)
        self.assertIn("INF1", text); self.assertNotIn("OTHER1", text); self.assertNotIn("OLD1", text)
        self.assertTrue(r["Content-Disposition"].startswith("attachment"))
        r, rows = self.csv("payments", status="completed", date_from=today - timedelta(days=2), date_to=today)
        self.assertEqual(len([x for x in rows if x and x[0].startswith("PAY-")]), 2)

    def test_export_is_never_truncated_but_page_is(self):
        for i in range(4):
            self.paid(0, plate=f"LIM{i}")
        with mock.patch("apps.reports.services.HTML_LIMIT", 2):
            self.client.force_login(self.admin)
            page = self.client.get(reverse("report", args=["sessions"])).content.decode()
            self.assertIn("أول الصفوف", page)
            r, rows = self.csv("sessions")
        self.assertEqual(len([x for x in rows if x and x[1].startswith("LIM")]), 4)

    def test_csv_formula_injection_neutralised(self):
        self.paid(0, customer_name="=HYPERLINK(\"http://evil\")")
        r, rows = self.csv("sessions")
        cells = [c for row in rows for c in row]
        self.assertIn("'=HYPERLINK(\"http://evil\")", cells)
        self.assertEqual((csv_safe("=1+1"), csv_safe("+5"), csv_safe("-2"), csv_safe("@x"), csv_safe("ok"), csv_safe(None)),
                         ("'=1+1", "'+5", "'-2", "'@x", "ok", ""))

    def test_export_permissions(self):
        self.paid(0)
        url = reverse("report", args=["sessions"]) + "?export=csv"
        self.client.logout(); self.assertEqual(self.client.get(url).status_code, 302)
        for role, code in (("Operator", 403), ("Cashier", 403), ("Manager", 200), ("Admin", 200)):
            self.client.force_login(make_user(role)); self.assertEqual(self.client.get(url).status_code, code, role)
            self.assertEqual(self.client.get(reverse("reports_index")).status_code, code, role)

    def test_export_is_audited_with_filters(self):
        self.paid(0)
        self.csv("sessions", facility=self.f.pk)
        log = AuditLog.objects.filter(action="EXPORT").latest("id")
        self.assertEqual(log.entity_id, "sessions"); self.assertIn("rows=1", log.details); self.assertIn(self.f.name, log.details)

    def test_invalid_filters_never_run_the_report(self):
        self.paid(0)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("report", args=["sessions"]), {"date_from": "nope"})
        self.assertContains(page, "alert-danger"); self.assertNotContains(page, "RPT1")
        r = self.client.get(reverse("report", args=["sessions"]), {"date_from": "nope", "export": "csv"})
        self.assertEqual(r.status_code, 400)
        r = self.client.get(reverse("report", args=["sessions"]), {"date_from": "2026-05-02", "date_to": "2026-05-01"})
        self.assertContains(r, "تاريخ البداية يجب")
        self.assertEqual(self.client.get(reverse("report", args=["unknown"])).status_code, 404)

    def test_every_report_renders_prints_and_exports(self):
        self.paid(0); self.client.force_login(self.admin)
        for slug in rs.REPORTS:
            page = self.client.get(reverse("report", args=[slug]))
            self.assertEqual(page.status_code, 200, slug)
            self.assertContains(page, "print-only")
            self.assertEqual(self.client.get(reverse("report", args=[slug]), {"export": "csv"}).status_code, 200, slug)
        idx = self.client.get(reverse("reports_index")).content.decode()
        for slug in rs.REPORTS:
            self.assertIn(reverse("report", args=[slug]), idx)
