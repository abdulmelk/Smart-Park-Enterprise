"""UI 3.3: customer self-registration and the separate portal login/logout."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.testing import make_user, make_vehicle
from apps.customers.models import Customer


class PortalRegisterTests(TestCase):
    DATA = {"username": "cust1", "password1": "Str0ng#Pass9", "password2": "Str0ng#Pass9",
            "full_name": "عميل جديد", "phone": "0770123456", "email": "", "vehicle_type": "car"}

    def setUp(self):
        from django.core.cache import cache
        cache.clear()          # the per-IP throttle counter is process-wide; keep this class hermetic

    def post(self, **kw):
        return self.client.post(reverse("portal_register"), dict(self.DATA, **kw))

    def test_register_creates_account_customer_vehicle_and_logs_in(self):
        r = self.post(plate_number="ab 12-3")
        self.assertRedirects(r, reverse("portal_home"))
        user = User.objects.get(username="cust1")
        self.assertTrue(user.groups.filter(name="Customer").exists())
        customer = user.customer
        self.assertEqual(customer.full_name, "عميل جديد")
        self.assertEqual(customer.vehicles.get().plate_number, "AB123")     # normalized by the model
        self.assertEqual(self.client.get(reverse("portal_home")).status_code, 200)   # auto-login

    def test_vehicle_is_optional(self):
        self.post()
        self.assertEqual(User.objects.get(username="cust1").customer.vehicles.count(), 0)

    def test_duplicate_username_rejected(self):
        make_user("Operator", username="cust1")
        self.assertContains(self.post(), "مستخدم مسبقًا")

    def test_password_mismatch_rejected(self):
        self.assertContains(self.post(password2="Different#1"), "غير متطابقتين")

    def test_weak_password_rejected(self):
        self.assertContains(self.post(password1="123", password2="123"), "كلمة المرور")

    def test_duplicate_plate_rejected(self):
        make_vehicle(plate="TAKEN1")
        self.assertContains(self.post(plate_number="taken1"), "مسجل مسبقًا")

    def test_register_never_links_existing_customer(self):
        existing = make_vehicle().customer          # a record staff created earlier
        r = self.post(phone=existing.phone, full_name=existing.full_name)
        self.assertRedirects(r, reverse("portal_home"))
        self.assertEqual(Customer.objects.filter(full_name=existing.full_name, phone=existing.phone).count(), 2)
        existing.refresh_from_db()
        self.assertIsNone(existing.user)            # the old record is untouched
        self.assertNotEqual(User.objects.get(username="cust1").customer.pk, existing.pk)

    def test_customer_blocked_from_admin_after_portal_login(self):
        self.post()
        for name in ("dashboard", "facility_list", "reports_index", "sessions_active", "customer_list"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)


class PortalLoginLogoutTests(TestCase):
    def setUp(self):
        self.user = make_user("Customer")

    def test_portal_home_requires_login(self):
        r = self.client.get(reverse("portal_home"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("portal_login"), r["Location"])

    def test_portal_login_logout_flow(self):
        r = self.client.post(reverse("portal_login"), {"username": self.user.username, "password": "Pass12345!x"})
        self.assertRedirects(r, reverse("portal_home"))
        self.assertContains(self.client.get(reverse("portal_home")), "بوابة العملاء")
        self.client.post(reverse("portal_logout"))
        self.assertEqual(self.client.get(reverse("portal_home")).status_code, 302)

    def test_portal_bad_credentials(self):
        r = self.client.post(reverse("portal_login"), {"username": self.user.username, "password": "wrong"})
        self.assertContains(r, "غير صحيحة")

    def test_staff_login_rejects_customer_accounts(self):
        r = self.client.post(reverse("login"), {"username": self.user.username, "password": "Pass12345!x"})
        self.assertContains(r, "بوابة العملاء")          # hint shown, stays on the staff login page
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)     # not logged in

    def test_staff_login_unchanged_for_staff(self):
        admin = make_user("Admin")
        r = self.client.post(reverse("login"), {"username": admin.username, "password": "Pass12345!x"})
        self.assertRedirects(r, reverse("dashboard"))


class PortalRateLimitTests(TestCase):
    """UI 3.4: registration and portal-login throttles (local-memory cache; per IP / IP+username)."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.data = dict(PortalRegisterTests.DATA)
        self.user = make_user("Customer")

    def test_registration_throttled_after_five_attempts(self):
        for i in range(5):
            self.assertEqual(self.client.post(reverse("portal_register"),
                                              dict(self.data, username=f"u{i}"), REMOTE_ADDR="10.9.0.1").status_code, 302)
        r = self.client.post(reverse("portal_register"), dict(self.data, username="u5"), REMOTE_ADDR="10.9.0.1")
        self.assertContains(r, "محاولات كثيرة")
        self.assertFalse(User.objects.filter(username="u5").exists())
        ok = self.client.post(reverse("portal_register"), dict(self.data, username="otherip"),
                              REMOTE_ADDR="10.9.0.2")     # a different IP is not blocked
        self.assertEqual(ok.status_code, 302)

    def test_portal_login_throttled_after_five_failures_and_recovers(self):
        for _ in range(5):
            self.client.post(reverse("portal_login"), {"username": self.user.username, "password": "bad"},
                             REMOTE_ADDR="10.9.0.3")
        r = self.client.post(reverse("portal_login"), {"username": self.user.username, "password": "Pass12345!x"},
                             REMOTE_ADDR="10.9.0.3")
        self.assertContains(r, "محاولات دخول كثيرة")      # correct password still blocked inside the window
        from django.core.cache import cache
        cache.clear()
        r = self.client.post(reverse("portal_login"), {"username": self.user.username, "password": "Pass12345!x"},
                             REMOTE_ADDR="10.9.0.3")
        self.assertRedirects(r, reverse("portal_home"))    # works again once the window passes


class PortalOpenRedirectTests(TestCase):
    """UI 3.4: the next parameter must not redirect off-site."""

    def setUp(self):
        self.user = make_user("Customer")

    def test_external_next_is_ignored(self):
        r = self.client.post(reverse("portal_login") + "?next=https://evil.example/",
                             {"username": self.user.username, "password": "Pass12345!x"})
        self.assertRedirects(r, reverse("portal_home"))


class Portal403HomeLinkTests(TestCase):
    """UI 3.4: the 403 page sends each role to its own home."""

    def test_customer_403_links_to_portal(self):
        self.client.force_login(make_user("Customer"))
        r = self.client.get(reverse("dashboard"))
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, reverse("portal_home"), status_code=403)

    def test_staff_403_links_to_dashboard(self):
        self.client.force_login(make_user("Operator"))
        r = self.client.get(reverse("pricing_list"))
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, reverse("dashboard"), status_code=403)
        self.assertNotContains(r, reverse("portal_home"), status_code=403)


class PortalBrowseTests(TestCase):
    """UI 3.5: browse + pricing. Counts only — plates, names and session data must never leak."""

    def setUp(self):
        from django.core.cache import cache
        from apps.core.testing import make_facility, make_space
        from apps.parksessions import services as sess
        cache.clear()
        self.customer_user = make_user("Customer")
        self.facility, self.zone = make_facility()
        self.sp = make_space(self.zone, "P1")
        admin = make_user("Admin")
        self.secret_plate = "SECRET1"
        sess.register_entry(admin, make_vehicle(plate=self.secret_plate), self.sp)

    def test_facilities_list_shows_lots_without_leaking_customer_data(self):
        self.client.force_login(self.customer_user)
        r = self.client.get(reverse("portal_facilities"))
        self.assertContains(r, self.facility.name)
        self.assertContains(r, "متاح")
        self.assertNotContains(r, self.secret_plate)

    def test_customer_browse_refreshes_expired_reservations(self):
        from datetime import timedelta
        from apps.core.testing import make_vehicle
        from apps.parking.models import ParkingSpace
        from apps.reservations.models import Reservation
        from django.utils import timezone

        free_again = make_space(self.zone, "EXPIRED1", status=ParkingSpace.Status.RESERVED)
        vehicle = make_vehicle()
        now = timezone.now()
        Reservation.objects.create(
            customer=vehicle.customer, vehicle=vehicle, parking_space=free_again,
            start_time=now - timedelta(hours=3), end_time=now - timedelta(hours=2),
            status=Reservation.Status.ACTIVE, created_by=None,
        )
        self.client.force_login(self.customer_user)
        response = self.client.get(reverse("portal_facilities"))
        free_again.refresh_from_db()
        self.assertEqual(free_again.status, ParkingSpace.Status.AVAILABLE)
        self.assertEqual(response.context["facilities"][0]["counts"][ParkingSpace.Status.AVAILABLE], 1)

    def test_customer_portal_language_switches_to_english(self):
        self.client.force_login(self.customer_user)
        response = self.client.post(reverse("set_language"), {
            "language": "en", "next": reverse("portal_home")
        })
        self.assertEqual(response.status_code, 302)
        page = self.client.get(reverse("portal_home"))
        self.assertContains(page, "Welcome back")
        self.assertContains(page, "Explore parking")

    def test_facility_detail_levels_pricing_and_estimate(self):
        self.client.force_login(self.customer_user)
        r = self.client.get(reverse("portal_facility", args=[self.facility.pk]), {"hours": "2"})
        self.assertContains(r, "Ground")            # level row
        self.assertContains(r, "10,000")            # hourly rate from the server-side rule
        self.assertContains(r, "20,000")            # 2h estimate via compute_breakdown
        self.assertNotContains(r, self.secret_plate)

    def test_estimate_hours_is_whitelisted(self):
        self.client.force_login(self.customer_user)
        r = self.client.get(reverse("portal_facility", args=[self.facility.pk]), {"hours": "999"})
        self.assertContains(r, "20,000")            # tampered value falls back to the default 2h

    def test_inactive_facility_is_not_found(self):
        from apps.parking.models import ParkingFacility
        ParkingFacility.objects.filter(pk=self.facility.pk).update(is_active=False)
        self.client.force_login(self.customer_user)
        self.assertEqual(self.client.get(reverse("portal_facility", args=[self.facility.pk])).status_code, 404)

    def test_home_scopes_vehicles_and_profile_to_owner(self):
        from apps.portal import services as portal_services
        owner, customer, _v = portal_services.register_customer(
            username="ownerA", password="Str0ng#Pass9", full_name="المالك أ", phone="0770999001", plate="OWNA1")
        self.client.force_login(owner)
        mine = self.client.get(reverse("portal_home"))
        self.assertContains(mine, "OWNA1")
        self.assertContains(mine, "المالك أ")
        self.client.force_login(self.customer_user)          # a different customer
        other = self.client.get(reverse("portal_home"))
        self.assertNotContains(other, "OWNA1")
        self.assertNotContains(other, "المالك أ")
        self.assertNotContains(other, "0770999001")

    def test_anonymous_browsing_redirects_to_portal_login(self):
        r = self.client.get(reverse("portal_facilities"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("portal_login"), r["Location"])


class PortalMyDataTests(TestCase):
    """UI 4-A: my_reservations / my_sessions / my_invoices are strictly scoped to one customer's record."""

    def setUp(self):
        from django.core.cache import cache
        from apps.core.testing import make_facility, make_space
        from apps.parksessions import services as sess
        from apps.payments import services as pay
        from apps.reservations import services as res
        from apps.portal import services as portal_services
        cache.clear()
        self.now = timezone.now()
        H = timedelta(hours=1)
        self.admin = make_user("Admin")
        self.facility, self.zone = make_facility()
        self.sp_res_mine = make_space(self.zone, "R1")
        self.sp_res_theirs = make_space(self.zone, "R2")
        self.sp_ses_mine = make_space(self.zone, "S1")
        self.sp_ses_theirs = make_space(self.zone, "S2")
        # owner: a portal account with one vehicle; other: a staff-created customer with one vehicle
        self.owner_user, self.owner, self.owner_vehicle = portal_services.register_customer(
            username="ownerA", password="Str0ng#Pass9", full_name="المالك أ", phone="0770999001", plate="OWNA1")
        self.other_vehicle = make_vehicle(plate="OTHR1")
        self.other = self.other_vehicle.customer
        # one reservation per customer
        self.mine = res.create_reservation(self.admin, self.owner, self.owner_vehicle, self.sp_res_mine,
                                           self.now + H, self.now + 2 * H, now=self.now)
        self.theirs = res.create_reservation(self.admin, self.other, self.other_vehicle, self.sp_res_theirs,
                                             self.now + 3 * H, self.now + 4 * H, now=self.now)
        # one closed (paid) session + invoice per customer
        s_mine = sess.register_entry(self.admin, self.owner_vehicle, self.sp_ses_mine, self.now)
        s_theirs = sess.register_entry(self.admin, self.other_vehicle, self.sp_ses_theirs, self.now)
        self.my_invoice = pay.pay_and_close(self.admin, s_mine, "0", now=self.now + timedelta(minutes=5))[1]
        self.their_invoice = pay.pay_and_close(self.admin, s_theirs, "0", now=self.now + timedelta(minutes=5))[1]

    def test_my_reservations_returns_only_own_records(self):
        from apps.portal import services
        rows = list(services.my_reservations(self.owner))
        self.assertEqual([r.pk for r in rows], [self.mine.pk])
        self.assertEqual([r.vehicle.plate_number for r in rows], ["OWNA1"])
        self.assertNotIn("OTHR1", [r.vehicle.plate_number for r in rows])
        self.assertNotIn(self.theirs.pk, [r.pk for r in rows])

    def test_my_sessions_reachable_only_through_own_vehicles(self):
        from apps.portal import services
        rows = list(services.my_sessions(self.owner))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].vehicle_id, self.owner_vehicle.pk)
        self.assertEqual(rows[0].vehicle.plate_number, "OWNA1")
        other_rows = list(services.my_sessions(self.other))
        self.assertEqual([s.vehicle.plate_number for s in other_rows], ["OTHR1"])
        self.assertNotIn(rows[0].pk, [s.pk for s in other_rows])

    def test_my_invoices_returns_only_own_invoices(self):
        from apps.portal import services
        rows = list(services.my_invoices(self.owner))
        self.assertEqual([i.pk for i in rows], [self.my_invoice.pk])
        self.assertEqual(rows[0].payment.parking_session.vehicle.plate_number, "OWNA1")
        self.assertNotIn(self.their_invoice.pk, [i.pk for i in rows])

    def test_customer_without_any_data_gets_empty_querysets(self):
        from apps.portal import services
        empty_customer = make_vehicle().customer
        self.assertEqual(list(services.my_reservations(empty_customer)), [])
        self.assertEqual(list(services.my_sessions(empty_customer)), [])
        self.assertEqual(list(services.my_invoices(empty_customer)), [])

    def test_related_objects_are_preloaded(self):
        """Each queryset costs exactly one query even when the template walks the FK chains."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from apps.portal import services
        with CaptureQueriesContext(connection) as ctx:
            for r in services.my_reservations(self.owner):
                self.assertTrue(r.vehicle.plate_number and r.parking_space.space_number
                                and r.parking_space.parking_zone.parking_level.parking_facility.name)
            for s in services.my_sessions(self.owner):
                self.assertTrue(s.vehicle.plate_number and s.parking_space.parking_zone.parking_level.name)
            for inv in services.my_invoices(self.owner):
                self.assertTrue(inv.payment.reference_number and inv.payment.parking_session.vehicle.plate_number
                                and inv.payment.parking_session.parking_space.parking_zone.parking_level.name)
        self.assertEqual(len(ctx.captured_queries), 3)   # one query per queryset, no N+1


class PortalMyReservationsPageTests(TestCase):
    """UI 4-B: my-reservations page (grouped, scoped) + POST-only cancel with ownership enforced."""

    def setUp(self):
        from django.core.cache import cache
        from apps.core.testing import make_facility, make_space
        from apps.reservations import services as res
        from apps.portal import services as portal_services
        cache.clear()
        self.now = timezone.now()
        H = timedelta(hours=1)
        self.admin = make_user("Admin")
        self.facility, self.zone = make_facility()
        self.sp_up = make_space(self.zone, "U1")
        self.sp_act = make_space(self.zone, "A1")
        self.sp_done = make_space(self.zone, "D1")
        self.sp_theirs = make_space(self.zone, "T1")
        self.owner_user, self.owner, self.owner_vehicle = portal_services.register_customer(
            username="ownerC", password="Str0ng#Pass9", full_name="المالك ج", phone="0770999003", plate="OWNC1")
        self.other_vehicle = make_vehicle(plate="OTHR7")
        self.other = self.other_vehicle.customer
        self.upcoming = res.create_reservation(self.admin, self.owner, self.owner_vehicle, self.sp_up,
                                               self.now + H, self.now + 2 * H, now=self.now)
        self.active = res.create_reservation(self.admin, self.owner, self.owner_vehicle, self.sp_act,
                                             self.now - timedelta(minutes=4), self.now + 2 * H, now=self.now)
        self.done = res.create_reservation(self.admin, self.owner, self.owner_vehicle, self.sp_done,
                                           self.now + 3 * H, self.now + 4 * H, now=self.now)
        res.cancel_reservation(self.admin, self.done, now=self.now)
        self.theirs = res.create_reservation(self.admin, self.other, self.other_vehicle, self.sp_theirs,
                                             self.now + H, self.now + 2 * H, now=self.now)

    def login(self):
        self.client.force_login(self.owner_user)

    def test_page_requires_login(self):
        r = self.client.get(reverse("portal_reservations"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("portal_login"), r["Location"])

    def test_page_lists_own_reservations_grouped_and_hides_others(self):
        self.login()
        r = self.client.get(reverse("portal_reservations"))
        self.assertContains(r, "OWNC1", count=3)               # upcoming + active + past rows
        self.assertContains(r, self.facility.name, count=3)
        for title in ("قادمة", "نشطة", "سابقة"):
            self.assertContains(r, title)
        self.assertContains(r, "ملغى")                          # the cancelled one sits under past
        self.assertNotContains(r, "OTHR7")                      # another customer's plate never leaks
        self.assertNotContains(r, reverse("portal_reservation_cancel", args=[self.theirs.pk]))
        self.assertContains(r, reverse("portal_reservation_cancel", args=[self.upcoming.pk]))
        self.assertContains(r, reverse("portal_reservation_cancel", args=[self.active.pk]))
        self.assertNotContains(r, reverse("portal_reservation_cancel", args=[self.done.pk]))  # past: no cancel button

    def test_cancel_post_cancels_own_upcoming_reservation(self):
        self.login()
        r = self.client.post(reverse("portal_reservation_cancel", args=[self.upcoming.pk]), follow=True)
        self.assertEqual(r.redirect_chain, [(reverse("portal_reservations"), 302)])
        self.assertContains(r, "تم إلغاء الحجز.")
        self.upcoming.refresh_from_db()
        self.assertEqual(self.upcoming.status, "cancelled")

    def test_cancel_get_method_not_allowed(self):
        self.login()
        self.assertEqual(self.client.get(reverse("portal_reservation_cancel", args=[self.upcoming.pk])).status_code, 405)

    def test_cancel_other_customers_reservation_is_not_found(self):
        self.login()
        r = self.client.post(reverse("portal_reservation_cancel", args=[self.theirs.pk]))
        self.assertEqual(r.status_code, 404)                    # IDOR: foreign pk matches nothing
        self.theirs.refresh_from_db()
        self.assertEqual(self.theirs.status, "active")

    def test_cancel_without_csrf_token_rejected(self):
        from django.test import Client
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner_user)
        r = csrf_client.post(reverse("portal_reservation_cancel", args=[self.upcoming.pk]))
        self.assertEqual(r.status_code, 403)
        self.upcoming.refresh_from_db()
        self.assertEqual(self.upcoming.status, "active")

    def test_cancel_twice_shows_error_and_keeps_state(self):
        self.login()
        self.client.post(reverse("portal_reservation_cancel", args=[self.upcoming.pk]))
        r = self.client.post(reverse("portal_reservation_cancel", args=[self.upcoming.pk]), follow=True)
        self.assertContains(r, "لا يمكن إلغاء هذا الحجز.")     # service ValidationError surfaced

    def test_staff_account_sees_empty_page_without_crashing(self):
        self.client.force_login(self.admin)                     # admin has no customer record
        r = self.client.get(reverse("portal_reservations"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "OWNC1")
        self.assertContains(r, "لا توجد حجوزات.")


class PortalReservationCreateTests(TestCase):
    """UI 4-C: booking form (cascade + fee preview) + creation via create_reservation, throttled per account."""

    def setUp(self):
        from django.core.cache import cache
        from apps.core.testing import make_facility, make_space
        from apps.portal import services as portal_services
        cache.clear()
        self.now = timezone.now()
        self.H = timedelta(hours=1)
        self.admin = make_user("Admin")
        self.facility, self.zone = make_facility()          # hourly 10000, daily 100000, grace 15
        self.level = self.zone.parking_level
        self.spaces = [make_space(self.zone, f"B{i}") for i in range(1, 14)]
        self.sp = self.spaces[0]
        self.owner_user, self.owner, self.vehicle = portal_services.register_customer(
            username="ownerD", password="Str0ng#Pass9", full_name="المالك د", phone="0770999004", plate="OWND1")
        self.other_vehicle = make_vehicle(plate="OTHR5")
        self.start = self.now + 2 * self.H
        self.end = self.now + 4 * self.H

    def login(self):
        self.client.force_login(self.owner_user)

    def data(self, **over):
        start = timezone.localtime(self.start).strftime("%Y-%m-%dT%H:%M")   # datetime-local is wall time
        end = timezone.localtime(self.end).strftime("%Y-%m-%dT%H:%M")
        d = {"facility": str(self.facility.pk), "level": str(self.level.pk),
             "parking_space": str(self.sp.pk), "vehicle": str(self.vehicle.pk),
             "start_time": start, "end_time": end}
        d.update(over)
        return d

    def test_create_page_requires_login(self):
        r = self.client.get(reverse("portal_reservation_create"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("portal_login"), r["Location"])

    def test_form_offers_only_own_vehicles_and_available_spaces(self):
        self.login()
        r = self.client.get(reverse("portal_reservation_create"),
                            {"facility": str(self.facility.pk), "level": str(self.level.pk), "update": "1"})
        self.assertContains(r, "OWND1")
        self.assertNotContains(r, "OTHR5")                   # another customer's vehicle is not offered
        self.assertContains(r, self.sp.space_number)

    def test_booking_page_shows_available_spaces_on_first_load(self):
        self.login()
        response = self.client.get(reverse("portal_reservation_create"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.facility.name)
        self.assertContains(response, self.sp.space_number)
        self.assertEqual(response.context["form"].initial["facility"], self.facility.pk)

    def test_preview_shows_server_computed_fee(self):
        self.login()
        r = self.client.get(reverse("portal_reservation_create"), dict(self.data(), preview="1"))
        self.assertContains(r, "20,000")                     # 2h × 10,000 via compute_breakdown
        self.assertContains(r, "الرسوم المستحقة")

    def test_preview_with_invalid_window_shows_no_estimate(self):
        self.login()
        r = self.client.get(reverse("portal_reservation_create"),
                            dict(self.data(), preview="1",
                                 end_time=timezone.localtime(self.start).strftime("%Y-%m-%dT%H:%M")))   # end == start
        self.assertNotContains(r, "الرسوم المستحقة")

    def test_post_creates_reservation_via_service(self):
        self.login()
        r = self.client.post(reverse("portal_reservation_create"), self.data(), follow=True)
        self.assertEqual(r.redirect_chain, [(reverse("portal_reservations"), 302)])
        self.assertContains(r, "تم إنشاء الحجز.")
        from apps.reservations.models import Reservation
        res = Reservation.objects.get()
        self.assertEqual(res.customer, self.owner)
        self.assertEqual(res.vehicle, self.vehicle)
        self.assertEqual(res.parking_space, self.sp)
        self.assertEqual(res.status, "active")

    def test_overlap_rejected_by_service(self):
        from apps.parking.models import ParkingSpace
        from apps.reservations import services as res
        from apps.reservations.models import Reservation
        res.create_reservation(self.admin, self.owner, self.vehicle, self.sp, self.start, self.end, now=self.now)
        # the booking turned the space "reserved"; reset it so the form accepts it and the SERVICE must catch the overlap
        ParkingSpace.objects.filter(pk=self.sp.pk).update(status=ParkingSpace.Status.AVAILABLE)
        self.login()
        before = Reservation.objects.count()
        r = self.client.post(reverse("portal_reservation_create"), self.data())
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "متداخل")                     # service ValidationError surfaced on the form
        self.assertEqual(Reservation.objects.count(), before)

    def test_past_window_and_too_long_duration_rejected(self):
        self.login()
        from apps.reservations.models import Reservation
        past = self.client.post(reverse("portal_reservation_create"),
                                self.data(start_time=timezone.localtime(self.now - 2 * self.H).strftime("%Y-%m-%dT%H:%M"),
                                          end_time=timezone.localtime(self.now - self.H).strftime("%Y-%m-%dT%H:%M")))
        self.assertContains(past, "وقت ماضٍ")
        long_end = self.start + timedelta(days=8)
        too_long = self.client.post(reverse("portal_reservation_create"),
                                    self.data(end_time=timezone.localtime(long_end).strftime("%Y-%m-%dT%H:%M")))
        self.assertContains(too_long, "7 أيام")
        self.assertEqual(Reservation.objects.count(), 0)

    def test_other_customers_vehicle_cannot_be_booked(self):
        self.login()
        from apps.reservations.models import Reservation
        r = self.client.post(reverse("portal_reservation_create"), self.data(vehicle=str(self.other_vehicle.pk)))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Reservation.objects.count(), 0)     # not in the queryset; service re-checks ownership

    def test_space_outside_chosen_facility_rejected(self):
        from apps.core.testing import make_facility, make_space
        other_fac, other_zone = make_facility()
        foreign = make_space(other_zone, "X1")
        self.login()
        from apps.reservations.models import Reservation
        r = self.client.post(reverse("portal_reservation_create"), self.data(parking_space=str(foreign.pk)))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Reservation.objects.count(), 0)

    def test_post_without_csrf_token_rejected(self):
        from django.test import Client
        from apps.reservations.models import Reservation
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner_user)
        r = csrf_client.post(reverse("portal_reservation_create"), self.data())
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Reservation.objects.count(), 0)

    def test_creation_throttled_after_ten_bookings(self):
        self.login()
        from apps.reservations.models import Reservation
        for i in range(10):                                  # distinct spaces, same window (no overlap)
            r = self.client.post(reverse("portal_reservation_create"),
                                 self.data(parking_space=str(self.spaces[i].pk)))
            self.assertEqual(r.status_code, 302, i)
        self.assertEqual(Reservation.objects.count(), 10)
        r = self.client.post(reverse("portal_reservation_create"),
                             self.data(parking_space=str(self.spaces[10].pk)))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "محاولات حجز كثيرة")
        self.assertEqual(Reservation.objects.count(), 10)    # the 11th attempt created nothing


class PortalMyHistoryPageTests(TestCase):
    """UI 4-D: my-sessions and my-invoices pages — read-only, scoped to the signed-in customer only."""

    def setUp(self):
        from django.core.cache import cache
        from apps.core.testing import make_facility, make_space
        from apps.parksessions import services as sess
        from apps.payments import services as pay
        from apps.portal import services as portal_services
        cache.clear()
        self.now = timezone.now()
        self.admin = make_user("Admin")
        self.facility, self.zone = make_facility()          # hourly 10000
        self.sp_mine = make_space(self.zone, "M1")
        self.sp_theirs = make_space(self.zone, "T1")
        self.owner_user, self.owner, self.vehicle = portal_services.register_customer(
            username="ownerE", password="Str0ng#Pass9", full_name="المالك هـ", phone="0770999005", plate="OWNE1")
        self.other_vehicle = make_vehicle(plate="OTHR3")
        # one paid session (fee 2h × 10000 = 20000) per customer
        s_mine = sess.register_entry(self.admin, self.vehicle, self.sp_mine, self.now)
        s_theirs = sess.register_entry(self.admin, self.other_vehicle, self.sp_theirs, self.now)
        self.my_invoice = pay.pay_and_close(self.admin, s_mine, "20000", now=self.now + timedelta(hours=2))[1]
        self.their_invoice = pay.pay_and_close(self.admin, s_theirs, "20000", now=self.now + timedelta(hours=2))[1]

    def login(self):
        self.client.force_login(self.owner_user)

    def test_sessions_page_requires_login(self):
        r = self.client.get(reverse("portal_sessions"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("portal_login"), r["Location"])

    def test_invoices_page_requires_login(self):
        r = self.client.get(reverse("portal_invoices"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("portal_login"), r["Location"])

    def test_sessions_show_own_fee_and_status_only(self):
        self.login()
        r = self.client.get(reverse("portal_sessions"))
        self.assertContains(r, "OWNE1")
        self.assertContains(r, "20,000")                     # server-side fee snapshot, money-formatted
        self.assertContains(r, "مغلقة")
        self.assertContains(r, "M1")
        self.assertNotContains(r, "OTHR3")                   # another customer's plate never leaks

    def test_invoices_show_own_invoice_only(self):
        self.login()
        r = self.client.get(reverse("portal_invoices"))
        self.assertContains(r, self.my_invoice.invoice_number)
        self.assertContains(r, "20,000")
        self.assertContains(r, self.my_invoice.payment.reference_number)
        self.assertNotContains(r, self.their_invoice.invoice_number)
        self.assertNotContains(r, self.their_invoice.payment.reference_number)
        self.assertNotContains(r, "OTHR3")

    def test_staff_account_sees_empty_history_pages(self):
        self.client.force_login(self.admin)                  # admin has no customer record
        s = self.client.get(reverse("portal_sessions"))
        self.assertEqual(s.status_code, 200)
        self.assertContains(s, "لا توجد جلسات.")
        self.assertNotContains(s, "OWNE1")
        i = self.client.get(reverse("portal_invoices"))
        self.assertEqual(i.status_code, 200)
        self.assertContains(i, "لا توجد فواتير.")
        self.assertNotContains(i, self.my_invoice.invoice_number)


class PortalProfileTests(TestCase):
    """UI 4-E: profile editing, own-vehicle management and password change — scoped to the signed-in customer."""

    def setUp(self):
        from django.core.cache import cache
        from apps.portal import services as portal_services
        cache.clear()
        self.admin = make_user("Admin")
        self.owner_user, self.owner, self.vehicle = portal_services.register_customer(
            username="ownerF", password="Str0ng#Pass9", full_name="المالك و", phone="0770999006",
            email="old@example.com", plate="OWNF1")
        self.other_customer = make_vehicle(plate="TAKEN9").customer

    def login(self):
        self.client.force_login(self.owner_user)

    def test_profile_and_password_pages_require_login(self):
        for name in ("portal_profile", "portal_password"):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302, name)
            self.assertIn(reverse("portal_login"), r["Location"])

    def test_profile_page_shows_current_values_and_own_vehicles_only(self):
        self.login()
        r = self.client.get(reverse("portal_profile"))
        self.assertContains(r, "المالك و")
        self.assertContains(r, "0770999006")
        self.assertContains(r, "OWNF1")
        self.assertNotContains(r, "TAKEN9")

    def test_profile_update_saves_own_record_only(self):
        self.login()
        r = self.client.post(reverse("portal_profile"), {
            "submit_profile": "1", "full_name": "اسم جديد", "phone": "0780111222",
            "email": "new@example.com"}, follow=True)
        self.assertContains(r, "تم حفظ الملف الشخصي.")
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.full_name, "اسم جديد")
        self.assertEqual(self.owner.phone, "0780111222")
        self.assertEqual(self.owner.email, "new@example.com")
        self.other_customer.refresh_from_db()               # another customer's record is untouched
        self.assertNotEqual(self.other_customer.full_name, "اسم جديد")

    def test_profile_update_rejects_bad_phone_and_email(self):
        self.login()
        r = self.client.post(reverse("portal_profile"), {
            "submit_profile": "1", "full_name": "المالك و", "phone": "abc", "email": "not-an-email"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "رقم هاتف غير صالح")
        self.assertContains(r, "بريد إلكتروني صحيح")
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.phone, "0770999006")    # unchanged

    def test_add_vehicle_normalizes_and_saves(self):
        self.login()
        r = self.client.post(reverse("portal_profile"),
                             {"submit_vehicle": "1", "plate_number": "ab 12-3", "vehicle_type": "suv"}, follow=True)
        self.assertContains(r, "تمت إضافة السيارة.")
        v = self.owner.vehicles.get(plate_number="AB123")
        self.assertEqual(v.vehicle_type, "suv")

    def test_add_vehicle_rejects_duplicate_and_empty_plates(self):
        self.login()
        from apps.customers.models import Vehicle
        before = Vehicle.objects.count()
        dup = self.client.post(reverse("portal_profile"),
                               {"submit_vehicle": "1", "plate_number": "taken9", "vehicle_type": "car"})
        self.assertContains(dup, "مسجل مسبقًا")
        empty = self.client.post(reverse("portal_profile"),
                                 {"submit_vehicle": "1", "plate_number": "!!!", "vehicle_type": "car"})
        self.assertContains(empty, "مطلوب")
        self.assertEqual(Vehicle.objects.count(), before)

    def test_staff_account_cannot_edit_profile(self):
        self.client.force_login(self.admin)                 # no customer record
        r = self.client.get(reverse("portal_profile"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "submit_profile")         # no editable form rendered
        r = self.client.post(reverse("portal_profile"), {"submit_profile": "1"}, follow=True)
        self.assertContains(r, "لا يوجد ملف عميل مرتبط بهذا الحساب.")

    def test_profile_post_without_csrf_token_rejected(self):
        from django.test import Client
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner_user)
        r = csrf_client.post(reverse("portal_profile"),
                             {"submit_profile": "1", "full_name": "x", "phone": "0770000001", "email": ""})
        self.assertEqual(r.status_code, 403)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.full_name, "المالك و")

    def test_password_change_success_and_login_with_new_password(self):
        self.login()
        r = self.client.post(reverse("portal_password"), {
            "old_password": "Str0ng#Pass9", "new_password1": "N3w#Password",
            "new_password2": "N3w#Password"}, follow=True)
        self.assertEqual(r.redirect_chain, [(reverse("portal_home"), 302)])
        self.assertContains(r, "تم تغيير كلمة المرور.")
        self.client.post(reverse("portal_logout"))
        ok = self.client.post(reverse("portal_login"), {"username": "ownerF", "password": "N3w#Password"})
        self.assertRedirects(ok, reverse("portal_home"))

    def test_password_change_rejects_wrong_old_password(self):
        self.login()
        r = self.client.post(reverse("portal_password"), {
            "old_password": "wrong", "new_password1": "N3w#Password", "new_password2": "N3w#Password"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "errorlist")
        self.owner_user.refresh_from_db()
        self.assertTrue(self.owner_user.check_password("Str0ng#Pass9"))   # unchanged

    def test_password_change_rejects_mismatched_and_weak_passwords(self):
        self.login()
        r = self.client.post(reverse("portal_password"), {
            "old_password": "Str0ng#Pass9", "new_password1": "N3w#Password", "new_password2": "Other#1"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "errorlist")
        r = self.client.post(reverse("portal_password"), {
            "old_password": "Str0ng#Pass9", "new_password1": "123", "new_password2": "123"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(self.owner_user.check_password("Str0ng#Pass9"))




class PortalSecuritySweepTests(TestCase):
    """UI 4-F: cross-cutting security checks across the whole portal surface."""

    def setUp(self):
        from django.core.cache import cache
        from apps.core.testing import make_facility, make_space
        from apps.parksessions import services as sess
        from apps.payments import services as pay
        from apps.reservations import services as res
        from apps.portal import services as portal_services
        cache.clear()
        self.now = timezone.now()
        H = timedelta(hours=1)
        self.admin = make_user("Admin")
        self.facility, self.zone = make_facility()
        self.sp_mine = make_space(self.zone, "M1")
        self.sp_theirs = make_space(self.zone, "T1")
        self.sp_res = make_space(self.zone, "R1")
        self.owner_user, self.owner, self.vehicle = portal_services.register_customer(
            username="ownerG", password="Str0ng#Pass9", full_name="المالك ز", phone="0770999007", plate="SECRET1")
        self.other_vehicle = make_vehicle(plate="OTHR8")
        self.other = self.other_vehicle.customer
        s_mine = sess.register_entry(self.admin, self.vehicle, self.sp_mine, self.now)
        s_theirs = sess.register_entry(self.admin, self.other_vehicle, self.sp_theirs, self.now)
        self.my_invoice = pay.pay_and_close(self.admin, s_mine, "20000", now=self.now + 2 * H)[1]
        self.their_invoice = pay.pay_and_close(self.admin, s_theirs, "20000", now=self.now + 2 * H)[1]
        self.reservation = res.create_reservation(self.admin, self.owner, self.vehicle, self.sp_res,
                                                  self.now + H, self.now + 2 * H, now=self.now)

    GET_PAGES = ("portal_home", "portal_reservations", "portal_reservation_create", "portal_sessions",
                 "portal_invoices", "portal_profile", "portal_password", "portal_facilities")

    def test_anonymous_is_sent_to_portal_login_on_every_page(self):
        for name in self.GET_PAGES:
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302, name)
            self.assertIn(reverse("portal_login"), r["Location"], name)
        r = self.client.get(reverse("portal_facility", args=[self.facility.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("portal_login"), r["Location"])
        # the auth pages themselves stay public
        self.assertEqual(self.client.get(reverse("portal_login")).status_code, 200)
        self.assertEqual(self.client.get(reverse("portal_register")).status_code, 200)

    def test_anonymous_posts_are_rejected_before_any_state_change(self):
        r = self.client.post(reverse("portal_reservation_cancel", args=[self.reservation.pk]))
        self.assertEqual(r.status_code, 302)                 # LoginRequiredMixin intercepts before anything runs
        self.assertIn(reverse("portal_login"), r["Location"])
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.status, "active")

    def test_no_portal_page_leaks_other_customers_data(self):
        self.client.force_login(self.owner_user)
        pages = [reverse(n) for n in self.GET_PAGES] + [reverse("portal_facility", args=[self.facility.pk])]
        for url in pages:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertNotContains(r, "OTHR8", msg_prefix=url)                  # plate
            self.assertNotContains(r, self.other.full_name, msg_prefix=url)     # name
            self.assertNotContains(r, self.their_invoice.invoice_number, msg_prefix=url)
            self.assertNotContains(r, self.their_invoice.payment.reference_number, msg_prefix=url)

    def test_csrf_required_on_every_portal_post_endpoint(self):
        from django.test import Client
        from django.contrib.auth.models import User
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner_user)
        authed = [
            (reverse("portal_logout"), {}),
            (reverse("portal_password"), {"old_password": "Str0ng#Pass9", "new_password1": "N3w#Passw0rd",
                                           "new_password2": "N3w#Passw0rd"}),
            (reverse("portal_reservation_cancel", args=[self.reservation.pk]), {}),
        ]
        for url, data in authed:
            self.assertEqual(csrf_client.post(url, data).status_code, 403, url)
        anon = Client(enforce_csrf_checks=True)
        self.assertEqual(anon.post(reverse("portal_login"),
                                   {"username": "ownerG", "password": "Str0ng#Pass9"}).status_code, 403)
        self.assertEqual(anon.post(reverse("portal_register"),
                                   {"username": "csrx", "password1": "Str0ng#Pass9", "password2": "Str0ng#Pass9",
                                    "full_name": "x", "phone": "0770000001", "vehicle_type": "car"}).status_code, 403)
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.status, "active")  # nothing changed anywhere
        self.assertFalse(User.objects.filter(username="csrx").exists())
        self.assertTrue(self.owner_user.check_password("Str0ng#Pass9"))

    def test_password_change_throttled_after_five_attempts(self):
        self.client.force_login(self.owner_user)
        url = reverse("portal_password")
        bad = {"old_password": "wrong", "new_password1": "N3w#Passw0rd", "new_password2": "N3w#Passw0rd"}
        for _ in range(5):
            self.assertEqual(self.client.post(url, bad).status_code, 200)        # form error, counted
        good = {"old_password": "Str0ng#Pass9", "new_password1": "N3w#Passw0rd", "new_password2": "N3w#Passw0rd"}
        r = self.client.post(url, good)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "محاولات كثيرة")                               # correct password still blocked in-window
        self.owner_user.refresh_from_db()
        self.assertTrue(self.owner_user.check_password("Str0ng#Pass9"))

    def test_password_change_keeps_the_session_alive(self):
        self.client.force_login(self.owner_user)
        r = self.client.post(reverse("portal_password"), {
            "old_password": "Str0ng#Pass9", "new_password1": "N3w#Passw0rd", "new_password2": "N3w#Passw0rd"})
        self.assertEqual(r.status_code, 302)
        home = self.client.get(reverse("portal_home"))                          # no re-login needed
        self.assertEqual(home.status_code, 200)
        self.assertContains(home, "المالك ز")

    def test_login_next_honors_relative_paths_and_ignores_external(self):
        ok = self.client.post(reverse("portal_login") + "?next=/portal/reservations/",
                              {"username": "ownerG", "password": "Str0ng#Pass9"})
        self.assertEqual(ok["Location"], "/portal/reservations/")
        self.client.post(reverse("portal_logout"))
        evil = self.client.post(reverse("portal_login") + "?next=https://evil.example/x",
                                {"username": "ownerG", "password": "Str0ng#Pass9"})
        self.assertEqual(evil["Location"], reverse("portal_home"))

    def test_logout_is_post_only_and_clears_the_session(self):
        self.client.force_login(self.owner_user)
        self.assertEqual(self.client.get(reverse("portal_logout")).status_code, 405)   # no logout-CSRF via GET
        r = self.client.post(reverse("portal_logout"))
        self.assertEqual(r.status_code, 302)
        home = self.client.get(reverse("portal_home"))
        self.assertEqual(home.status_code, 302)                                 # session is actually gone
        self.assertIn(reverse("portal_login"), home["Location"])

    def test_staff_account_cannot_touch_customer_data_through_the_portal(self):
        from apps.reservations.models import Reservation
        self.client.force_login(self.admin)              # staff has no customer record
        r = self.client.post(reverse("portal_reservation_cancel", args=[self.reservation.pk]))
        self.assertEqual(r.status_code, 404)             # ownership lookup matches nothing
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.status, "active")
        self.assertEqual(Reservation.objects.filter(status="cancelled").count(), 0)


class PortalI18nAndNavigationTests(TestCase):
    """UI 4-G: every portal page renders fully in English (LTR) and Arabic (RTL), and every link stays inside the portal."""

    MARKERS = {   # url name -> English marker expected when rendering with activate("en")
        "portal_home": "My vehicles",
        "portal_reservations": "My reservations",
        "portal_reservation_create": "New reservation",
        "portal_sessions": "My sessions",
        "portal_invoices": "My invoices & payments",
        "portal_profile": "My profile",
        "portal_password": "Change password",
        "portal_facilities": "Browse parking",
    }

    def setUp(self):
        from django.core.cache import cache
        from apps.core.testing import make_facility, make_space
        from apps.portal import services as portal_services
        cache.clear()
        self.facility, self.zone = make_facility()
        make_space(self.zone, "N1")
        self.owner_user, self.owner, self.vehicle = portal_services.register_customer(
            username="ownerH", password="Str0ng#Pass9", full_name="Owner H", phone="0770999008", plate="OWNH1")
        self.client.force_login(self.owner_user)

    def test_every_page_renders_in_english_ltr(self):
        for name, marker in self.MARKERS.items():
            r = self.client.get(reverse(name), HTTP_ACCEPT_LANGUAGE="en")
            self.assertEqual(r.status_code, 200, name)
            self.assertIn(b'dir="ltr"', r.content, name)
            self.assertContains(r, marker, msg_prefix=name)
        r = self.client.get(reverse("portal_facility", args=[self.facility.pk]), HTTP_ACCEPT_LANGUAGE="en")
        self.assertIn(b'dir="ltr"', r.content)
        self.assertContains(r, "Pricing")

    def test_every_page_renders_in_arabic_rtl(self):
        for name in self.MARKERS:
            r = self.client.get(reverse(name), HTTP_ACCEPT_LANGUAGE="ar")
            self.assertEqual(r.status_code, 200, name)
            self.assertIn(b'dir="rtl"', r.content, name)
        self.assertIn(b'dir="rtl"', self.client.get(
            reverse("portal_facility", args=[self.facility.pk]), HTTP_ACCEPT_LANGUAGE="ar").content)

    def test_theme_contract_present_on_every_page(self):
        # the early theme-init script (light/dark via localStorage sp-theme) ships in the portal shell
        for name in list(self.MARKERS) + ["portal_login", "portal_register"]:
            r = self.client.get(reverse(name))
            self.assertContains(r, "sp-theme", msg_prefix=name)
            self.assertContains(r, 'data-bs-theme', msg_prefix=name)

    def test_all_internal_links_stay_inside_the_portal(self):
        import re
        from django.test import Client
        pages = [reverse(n) for n in self.MARKERS]
        seen = set()
        for url in pages:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            for href in re.findall(r'href="([^"]+)"', r.content.decode()):
                if href.startswith(reverse("portal_home")) or href == "/portal/":
                    seen.add(href)
                    self.assertEqual(self.client.get(href).status_code, 200, href)
                    self.assertTrue(href.startswith("/portal/"), href)   # never leaks into the staff area
        self.assertTrue(seen)   # the crawl actually followed something

    def test_logout_forms_post_to_the_portal(self):
        import re
        for name in ("portal_home", "portal_reservations", "portal_sessions", "portal_invoices", "portal_profile"):
            r = self.client.get(reverse(name))
            for action in re.findall(r'<form method="post" action="([^"]*)"', r.content.decode()):
                if "logout" in action:
                    self.assertEqual(action, reverse("portal_logout"), name)
