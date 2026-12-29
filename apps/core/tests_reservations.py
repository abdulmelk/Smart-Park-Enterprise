from datetime import timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.parking.models import ParkingSpace
from apps.parksessions import services as sess
from apps.parksessions.models import ParkingSession
from apps.reservations import services as resv
from apps.reservations.models import Reservation

H = timedelta(hours=1)


class Base(TestCase):
    def setUp(self):
        self.admin = make_user("Admin")
        self.f, self.zone = make_facility()
        self.sp = [make_space(self.zone, str(i)) for i in range(1, 4)]
        self.v = make_vehicle(plate="RES 1")
        self.now = timezone.now()

    def make(self, start, end, space=None, vehicle=None):
        v = vehicle or self.v
        return resv.create_reservation(self.admin, v.customer, v, space or self.sp[0], start, end, self.now)


class LifecycleTests(Base):
    def test_phases_upcoming_active_expired_completed_cancelled(self):
        up = self.make(self.now + 2 * H, self.now + 3 * H, self.sp[0], make_vehicle())
        act = self.make(self.now - timedelta(minutes=1), self.now + H, self.sp[1], make_vehicle())
        self.assertEqual((up.phase(self.now), act.phase(self.now)), ("upcoming", "active"))
        self.assertEqual(act.phase(self.now + 2 * H), "expired")
        cancelled = self.make(self.now + 5 * H, self.now + 6 * H, self.sp[2], make_vehicle())
        resv.cancel_reservation(self.admin, cancelled, self.now); cancelled.refresh_from_db()
        self.assertEqual(cancelled.phase(self.now), "cancelled")
        done = resv.convert_to_session(self.admin, act, self.now)
        act.refresh_from_db(); self.assertEqual(act.phase(self.now), "completed"); self.assertEqual(done.status, "active")

    def test_expiry_marks_and_releases_space(self):
        r = self.make(self.now - timedelta(minutes=1), self.now + H)
        self.sp[0].refresh_from_db(); self.assertEqual(self.sp[0].status, "reserved")
        n = resv.expire_overdue(self.now + 2 * H)
        r.refresh_from_db(); self.sp[0].refresh_from_db()
        self.assertEqual((n, r.status, self.sp[0].status), (1, "expired", "available"))
        self.assertEqual(resv.expire_overdue(self.now + 3 * H), 0)

    def test_cannot_cancel_finished_or_expired(self):
        r = self.make(self.now + H, self.now + 2 * H)
        resv.cancel_reservation(self.admin, r, self.now)
        with self.assertRaises(ValidationError): resv.cancel_reservation(self.admin, r, self.now)
        r2 = self.make(self.now + 3 * H, self.now + 4 * H)
        with self.assertRaises(ValidationError): resv.cancel_reservation(self.admin, r2, self.now + 5 * H)

    def test_overlap_rules_including_expired_and_cancelled_not_blocking(self):
        a = self.make(self.now + H, self.now + 3 * H)
        with self.assertRaisesMessage(ValidationError, "متداخل"): self.make(self.now + 2 * H, self.now + 4 * H, vehicle=make_vehicle())
        self.make(self.now + 3 * H, self.now + 4 * H, vehicle=make_vehicle())          # adjacent is fine
        resv.cancel_reservation(self.admin, a, self.now)
        self.make(self.now + H, self.now + 2 * H, vehicle=make_vehicle())              # cancelled slot is free again


class UpdateTests(Base):
    def test_update_upcoming_all_fields_and_audit(self):
        r = self.make(self.now + H, self.now + 2 * H)
        other = make_vehicle()
        resv.update_reservation(self.admin, r, other.customer, other, self.sp[1], self.now + 2 * H, self.now + 4 * H, self.now)
        r.refresh_from_db()
        self.assertEqual((r.vehicle_id, r.parking_space_id), (other.pk, self.sp[1].pk))
        self.assertTrue(AuditLog.objects.filter(action="RES_UPDATE").exists())

    def test_update_ignores_itself_in_overlap_but_blocks_others(self):
        r1 = self.make(self.now + H, self.now + 2 * H)
        self.make(self.now + 3 * H, self.now + 4 * H, vehicle=make_vehicle())
        resv.update_reservation(self.admin, r1, self.v.customer, self.v, self.sp[0], self.now + H, self.now + 2 * H + timedelta(minutes=30), self.now)
        with self.assertRaisesMessage(ValidationError, "متداخل"):
            resv.update_reservation(self.admin, r1, self.v.customer, self.v, self.sp[0], self.now + H, self.now + 3 * H + timedelta(minutes=30), self.now)

    def test_active_reservation_only_end_time_can_change(self):
        r = self.make(self.now - timedelta(minutes=5), self.now + H)
        resv.update_reservation(self.admin, r, self.v.customer, self.v, self.sp[0], r.start_time, self.now + 2 * H, self.now)
        with self.assertRaisesMessage(ValidationError, "النهاية فقط"):
            resv.update_reservation(self.admin, r, self.v.customer, self.v, self.sp[1], r.start_time, self.now + 2 * H, self.now)

    def test_finished_reservations_are_immutable_and_invalid_ranges_rejected(self):
        r = self.make(self.now + H, self.now + 2 * H)
        with self.assertRaises(ValidationError): resv.update_reservation(self.admin, r, self.v.customer, self.v, self.sp[0], self.now + 2 * H, self.now + H, self.now)
        with self.assertRaises(ValidationError): resv.update_reservation(self.admin, r, self.v.customer, self.v, self.sp[0], self.now + H, self.now + 20 * 24 * H, self.now)
        resv.cancel_reservation(self.admin, r, self.now)
        with self.assertRaisesMessage(ValidationError, "لا يمكن تعديل"):
            resv.update_reservation(self.admin, r, self.v.customer, self.v, self.sp[0], self.now + H, self.now + 2 * H, self.now)


class ConversionTests(Base):
    def test_active_reservation_converts_atomically(self):
        r = self.make(self.now - timedelta(minutes=1), self.now + H)
        s = resv.convert_to_session(self.admin, r, self.now)
        r.refresh_from_db(); self.sp[0].refresh_from_db()
        self.assertEqual((s.vehicle_id, s.parking_space_id, s.status), (self.v.pk, self.sp[0].pk, "active"))
        self.assertEqual((r.status, self.sp[0].status), ("completed", "occupied"))
        actions = set(AuditLog.objects.values_list("action", flat=True)); self.assertTrue({"ENTRY", "RES_CONVERT"} <= actions)

    def test_early_arrival_window(self):
        r = self.make(self.now + timedelta(minutes=10), self.now + 2 * H)
        s = resv.convert_to_session(self.admin, r, self.now)
        self.assertEqual(s.status, "active")
        r2 = self.make(self.now + 3 * H, self.now + 4 * H, self.sp[1], make_vehicle())
        with self.assertRaisesMessage(ValidationError, "لم يحن"): resv.convert_to_session(self.admin, r2, self.now)

    def test_expired_cancelled_or_completed_cannot_convert(self):
        r = self.make(self.now - timedelta(minutes=1), self.now + H)
        with self.assertRaisesMessage(ValidationError, "انتهى"): resv.convert_to_session(self.admin, r, self.now + 2 * H)
        resv.cancel_reservation(self.admin, r, self.now)
        with self.assertRaises(ValidationError): resv.convert_to_session(self.admin, r, self.now)

    def test_vehicle_with_open_session_rolls_back_and_keeps_reservation(self):
        sess.register_entry(self.admin, self.v, self.sp[2], self.now)
        r = self.make(self.now - timedelta(minutes=1), self.now + H)
        with self.assertRaisesMessage(ValidationError, "نشطة"): resv.convert_to_session(self.admin, r, self.now)
        r.refresh_from_db(); self.sp[0].refresh_from_db()
        self.assertEqual((r.status, self.sp[0].status, ParkingSession.objects.count()), ("active", "reserved", 1))

    def test_occupied_space_blocks_and_rolls_back(self):
        r = self.make(self.now + timedelta(minutes=5), self.now + H)
        sess.register_entry(self.admin, make_vehicle(), self.sp[0], self.now)      # someone parks there before the reservation starts
        with self.assertRaisesMessage(ValidationError, "مشغول"): resv.convert_to_session(self.admin, r, self.now)
        r.refresh_from_db(); self.assertEqual((r.status, ParkingSession.objects.count()), ("active", 1))

    def test_failure_during_conversion_rolls_back_everything(self):
        r = self.make(self.now - timedelta(minutes=1), self.now + H)
        with mock.patch("apps.parksessions.services.audit", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError): resv.convert_to_session(self.admin, r, self.now)
        r.refresh_from_db(); self.sp[0].refresh_from_db()
        self.assertEqual((r.status, self.sp[0].status, ParkingSession.objects.count()), ("active", "reserved", 0))

    def test_register_entry_rejects_mismatched_reservation(self):
        r = self.make(self.now - timedelta(minutes=1), self.now + H)
        with self.assertRaisesMessage(ValidationError, "لا تطابق"):
            sess.register_entry(self.admin, make_vehicle(), self.sp[0], self.now, reservation=r)
        with self.assertRaisesMessage(ValidationError, "لا تطابق"):
            sess.register_entry(self.admin, self.v, self.sp[1], self.now, reservation=r)

    def test_other_vehicle_cannot_take_reserved_space_directly(self):
        self.make(self.now - timedelta(minutes=1), self.now + H)
        with self.assertRaisesMessage(ValidationError, "محجوز"): sess.register_entry(self.admin, make_vehicle(), self.sp[0], self.now)


class ReservationViewTests(Base):
    def test_list_phase_date_facility_filters(self):
        up = self.make(self.now + 2 * H, self.now + 3 * H, self.sp[0], make_vehicle(plate="UP1"))
        act = self.make(self.now - timedelta(minutes=1), self.now + H, self.sp[1], make_vehicle(plate="ACT1"))
        self.client.force_login(self.admin)
        r = self.client.get(reverse("reservation_list"), {"phase": "upcoming"}); self.assertContains(r, "UP1"); self.assertNotContains(r, "ACT1")
        r = self.client.get(reverse("reservation_list"), {"phase": "active"}); self.assertContains(r, "ACT1"); self.assertNotContains(r, "UP1")
        tomorrow = (timezone.localdate() + timedelta(days=3)).isoformat()
        self.assertNotContains(self.client.get(reverse("reservation_list"), {"date": tomorrow}), "UP1")
        self.assertContains(self.client.get(reverse("reservation_list"), {"date": timezone.localdate().isoformat()}), "ACT1")
        f2, z2 = make_facility()
        self.assertNotContains(self.client.get(reverse("reservation_list"), {"facility": f2.pk}), "ACT1")
        self.assertEqual(self.client.get(reverse("reservation_list"), {"date": "garbage"}).status_code, 200)

    def test_expired_shown_after_end(self):
        r = self.make(self.now + H, self.now + 2 * H)
        Reservation.objects.filter(pk=r.pk).update(start_time=self.now - 3 * H, end_time=self.now - H)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("reservation_list"), {"phase": "expired"}), "RES1")
        r.refresh_from_db(); self.assertEqual(r.status, "expired")

    def test_edit_flow_via_ui(self):
        r = self.make(self.now + H, self.now + 2 * H)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("reservation_edit", args=[r.pk]))
        self.assertEqual(page.status_code, 200)
        fmt = lambda t: timezone.localtime(t).strftime("%Y-%m-%dT%H:%M")
        data = {"customer": self.v.customer.pk, "vehicle": self.v.pk, "parking_space": self.sp[1].pk,
                "start_time": fmt(self.now + H), "end_time": fmt(self.now + 3 * H)}
        resp = self.client.post(reverse("reservation_edit", args=[r.pk]), data)
        self.assertRedirects(resp, reverse("reservation_list"))
        r.refresh_from_db(); self.assertEqual(r.parking_space_id, self.sp[1].pk)
        Reservation.objects.filter(pk=r.pk).update(status="cancelled")
        self.assertContains(self.client.post(reverse("reservation_edit", args=[r.pk]), data), "لا يمكن تعديل")

    def test_convert_view_permissions_and_flow(self):
        r = self.make(self.now - timedelta(minutes=1), self.now + H)
        url = reverse("reservation_convert", args=[r.pk])
        self.client.logout(); self.assertEqual(self.client.post(url).status_code, 302)
        for role in ("Cashier", "Manager"):
            self.client.force_login(make_user(role)); self.assertEqual(self.client.post(url).status_code, 403, role)
        self.client.force_login(make_user("Operator"))
        self.assertEqual(self.client.get(url).status_code, 405)
        resp = self.client.post(url)
        s = ParkingSession.objects.get(); self.assertRedirects(resp, reverse("session_detail", args=[s.pk]))
        r.refresh_from_db(); self.assertEqual(r.status, "completed")
        self.assertEqual(self.client.post(url, follow=True).status_code, 200)        # second attempt -> message, no 2nd session
        self.assertEqual(ParkingSession.objects.count(), 1)

    def test_entry_page_offers_conversion_for_arriving_vehicle(self):
        r = self.make(self.now - timedelta(minutes=1), self.now + H)
        self.client.force_login(make_user("Operator"))
        body = self.client.get(reverse("session_entry"), {"plate": "RES1"}).content.decode()
        self.assertIn(reverse("reservation_convert", args=[r.pk]), body)

    def test_operator_cannot_manage_reservations_and_cancel_is_post_only(self):
        r = self.make(self.now + H, self.now + 2 * H)
        self.client.force_login(make_user("Operator"))
        for name in ("reservation_list", "reservation_create"): self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.assertEqual(self.client.post(reverse("reservation_edit", args=[r.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("reservation_cancel", args=[r.pk])).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("reservation_cancel", args=[r.pk])).status_code, 405)


class CancelRedirectValidationTests(Base):
    """UI 3.4: cancel honors a safe relative next but never redirects off-site (open redirect fix)."""

    def test_safe_next_honored_and_external_next_ignored(self):
        self.client.force_login(self.admin)
        r1 = self.make(self.now + H, self.now + 2 * H)
        safe = self.client.post(reverse("reservation_cancel", args=[r1.pk]), {"next": "/reservations/?phase=upcoming"})
        self.assertEqual(safe["Location"], "/reservations/?phase=upcoming")
        r2 = self.make(self.now + 3 * H, self.now + 4 * H, space=self.sp[1])
        evil = self.client.post(reverse("reservation_cancel", args=[r2.pk]), {"next": "https://evil.example/x"})
        self.assertEqual(evil["Location"], reverse("reservation_list"))
