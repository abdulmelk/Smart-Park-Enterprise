from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.core.models import AuditLog
from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.parking.models import ParkingSpace, ParkingZone
from apps.parking.services import set_space_status
from apps.parksessions import services as sess
from apps.parksessions.models import ParkingSession
from apps.payments import services as pay
from apps.payments.models import Invoice, Payment
from apps.pricing.models import PricingRule
from apps.pricing.services import save_rule
from apps.reservations import services as resv
from apps.reservations.models import Reservation

S = ParkingSpace.Status


class Base(TestCase):
    def setUp(self):
        self.admin = make_user("Admin")
        self.facility, self.zone = make_facility()
        self.space = make_space(self.zone, "1")
        self.vehicle = make_vehicle()
        self.now = timezone.now()


class SessionServiceTests(Base):
    def test_entry_occupies_space_and_snapshots_pricing(self):
        s = sess.register_entry(self.admin, self.vehicle, self.space, self.now)
        self.space.refresh_from_db()
        self.assertEqual(self.space.status, S.OCCUPIED)
        self.assertEqual(s.applied_hourly_rate, Decimal("10000"))
        self.assertTrue(AuditLog.objects.filter(action="ENTRY").exists())

    def test_cannot_use_occupied_space(self):
        sess.register_entry(self.admin, self.vehicle, self.space, self.now)
        with self.assertRaisesMessage(ValidationError, "مشغول"):
            sess.register_entry(self.admin, make_vehicle(), self.space, self.now)

    def test_same_vehicle_twice(self):
        sess.register_entry(self.admin, self.vehicle, self.space, self.now)
        with self.assertRaisesMessage(ValidationError, "نشطة"):
            sess.register_entry(self.admin, self.vehicle, make_space(self.zone, "2"), self.now)

    def test_maintenance_space_rejected(self):
        sp = make_space(self.zone, "M", status=S.MAINTENANCE)
        with self.assertRaises(ValidationError):
            sess.register_entry(self.admin, self.vehicle, sp, self.now)

    def test_db_constraint_blocks_duplicate_open_session(self):
        s = sess.register_entry(self.admin, self.vehicle, self.space, self.now)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ParkingSession.objects.create(vehicle=self.vehicle, parking_space=make_space(self.zone, "9"),
                                          entry_time=self.now, applied_hourly_rate=1, applied_daily_rate=1,
                                          applied_grace_period=0)

    def test_price_change_after_entry_does_not_affect_session(self):
        s = sess.register_entry(self.admin, self.vehicle, self.space, self.now)
        rule = PricingRule.objects.get(parking_facility=self.facility, is_active=True)
        rule.hourly_rate = Decimal("99999")
        save_rule(self.admin, rule)
        s = sess.request_exit(self.admin, s, self.now + timedelta(minutes=30))
        self.assertEqual(s.calculated_fee, Decimal("10000.00"))

    def test_exit_twice_rejected(self):
        s = sess.register_entry(self.admin, self.vehicle, self.space, self.now)
        sess.request_exit(self.admin, s, self.now + timedelta(minutes=30))
        with self.assertRaises(ValidationError):
            sess.request_exit(self.admin, s, self.now + timedelta(minutes=40))

    def test_set_space_status_rules(self):
        set_space_status(self.admin, self.space, S.MAINTENANCE)
        self.space.refresh_from_db()
        self.assertEqual(self.space.status, S.MAINTENANCE)
        with self.assertRaises(ValidationError):
            set_space_status(self.admin, self.space, S.OCCUPIED)


class PaymentServiceTests(Base):
    def open_session(self, minutes=90):
        s = sess.register_entry(self.admin, self.vehicle, self.space, self.now)
        return s, self.now + timedelta(minutes=minutes)

    def test_full_settlement(self):
        s, exit_at = self.open_session(90)
        payment, invoice = pay.pay_and_close(self.admin, s, "20000", now=exit_at)
        s.refresh_from_db(); self.space.refresh_from_db()
        self.assertEqual(s.status, ParkingSession.Status.CLOSED)
        self.assertEqual(self.space.status, S.AVAILABLE)
        self.assertEqual(payment.amount, Decimal("20000.00"))
        self.assertEqual(invoice.total_amount, payment.amount)
        self.assertEqual(s.closed_by, self.admin)

    def test_wrong_amount_rolls_back_everything(self):
        s, exit_at = self.open_session(90)
        with self.assertRaises(ValidationError):
            pay.pay_and_close(self.admin, s, "1", now=exit_at)
        s.refresh_from_db(); self.space.refresh_from_db()
        self.assertEqual(s.status, ParkingSession.Status.ACTIVE)   # exit marking rolled back too
        self.assertIsNone(s.exit_time)
        self.assertEqual(self.space.status, S.OCCUPIED)
        self.assertEqual(Payment.objects.count(), 0)

    def test_invalid_amount_text_and_negative(self):
        s, exit_at = self.open_session(90)
        for bad in ("abc", "-5", ""):
            with self.assertRaises(ValidationError):
                pay.pay_and_close(self.admin, s, bad, now=exit_at)

    def test_double_payment_and_double_close(self):
        s, exit_at = self.open_session(90)
        pay.pay_and_close(self.admin, s, "20000", now=exit_at)
        with self.assertRaises(ValidationError):
            pay.pay_and_close(self.admin, s, "20000", now=exit_at)
        self.assertEqual(Payment.objects.filter(status="completed").count(), 1)

    def test_two_step_exit_then_pay(self):
        s, exit_at = self.open_session(70)
        sess.request_exit(self.admin, s, exit_at)
        self.space.refresh_from_db()
        self.assertEqual(self.space.status, S.OCCUPIED)          # still occupied until paid
        pay.pay_and_close(make_user("Cashier"), s, "20000", now=exit_at + timedelta(minutes=5))
        s.refresh_from_db()
        self.assertEqual(s.exit_time, exit_at)                   # exit time frozen at operator step
        self.assertEqual(s.status, "closed")

    def test_zero_fee_session(self):
        s, exit_at = self.open_session(5)
        payment, invoice = pay.pay_and_close(self.admin, s, "0", now=exit_at)
        self.assertEqual(invoice.total_amount, Decimal("0.00"))

    def test_invoice_numbers_unique_sequential(self):
        nums = []
        for i in range(3):
            v = make_vehicle(); sp = make_space(self.zone, f"X{i}")
            s = sess.register_entry(self.admin, v, sp, self.now)
            nums.append(pay.pay_and_close(self.admin, s, "10000", now=self.now + timedelta(minutes=30))[1].invoice_number)
        self.assertEqual(len(set(nums)), 3)
        self.assertEqual(nums, sorted(nums))

    def test_financial_records_cannot_be_deleted_or_edited(self):
        s, exit_at = self.open_session(90)
        payment, invoice = pay.pay_and_close(self.admin, s, "20000", now=exit_at)
        with self.assertRaises(PermissionError): payment.delete()
        with self.assertRaises(PermissionError): Payment.objects.all().delete()
        with self.assertRaises(PermissionError): invoice.delete()
        with self.assertRaises(PermissionError): Invoice.objects.all().delete()
        with self.assertRaises(PermissionError): s.delete()
        payment.amount = Decimal("1")
        with self.assertRaises(PermissionError): payment.save()
        invoice.total_amount = Decimal("1")
        with self.assertRaises(PermissionError): invoice.save()

    def test_audit_log_append_only(self):
        sess.register_entry(self.admin, self.vehicle, self.space, self.now)
        log = AuditLog.objects.first()
        with self.assertRaises(PermissionError): log.delete()
        log.details = "x"
        with self.assertRaises(PermissionError): log.save()


class ReservationServiceTests(Base):
    def setUp(self):
        super().setUp()
        self.start = self.now + timedelta(hours=1)
        self.end = self.now + timedelta(hours=3)

    def reserve(self, start=None, end=None, vehicle=None, space=None):
        vehicle = vehicle or self.vehicle
        return resv.create_reservation(self.admin, vehicle.customer, vehicle, space or self.space,
                                       start or self.start, end or self.end, self.now)

    def test_create_and_overlap_rules(self):
        self.reserve()
        with self.assertRaisesMessage(ValidationError, "متداخل"):
            self.reserve(self.now + timedelta(hours=2), self.now + timedelta(hours=4), make_vehicle())
        # adjacent period is fine
        self.reserve(self.end, self.end + timedelta(hours=1), make_vehicle())

    def test_invalid_ranges(self):
        with self.assertRaises(ValidationError): self.reserve(self.end, self.start)
        with self.assertRaises(ValidationError): self.reserve(self.now - timedelta(days=1), self.now + timedelta(hours=1))
        with self.assertRaises(ValidationError): self.reserve(self.start, self.start + timedelta(days=30))

    def test_vehicle_must_belong_to_customer(self):
        other = make_vehicle()
        with self.assertRaises(ValidationError):
            resv.create_reservation(self.admin, self.vehicle.customer, other, self.space, self.start, self.end, self.now)

    def test_cancel_frees_slot(self):
        r = self.reserve()
        resv.cancel_reservation(self.admin, r, self.now)
        self.reserve(vehicle=make_vehicle())  # same window works now
        with self.assertRaises(ValidationError):
            resv.cancel_reservation(self.admin, r, self.now)

    def test_active_reservation_marks_space_reserved_and_blocks_others(self):
        r = self.reserve(self.now - timedelta(minutes=1), self.end)
        self.space.refresh_from_db()
        self.assertEqual(self.space.status, S.RESERVED)
        with self.assertRaisesMessage(ValidationError, "محجوز"):
            sess.register_entry(self.admin, make_vehicle(), self.space, self.now)
        s = sess.register_entry(self.admin, self.vehicle, self.space, self.now)   # owner may enter
        r.refresh_from_db()
        self.assertEqual(r.status, Reservation.Status.COMPLETED)
        self.assertEqual(s.status, "active")

    def test_cancel_releases_reserved_space(self):
        r = self.reserve(self.now - timedelta(minutes=1), self.end)
        resv.cancel_reservation(self.admin, r, self.now)
        self.space.refresh_from_db()
        self.assertEqual(self.space.status, S.AVAILABLE)


class IntegrationLifecycleTest(TestCase):
    """customer -> vehicle -> facility/space -> entry -> fee -> pay -> invoice -> close -> release."""

    def test_full_cycle(self):
        from apps.customers.models import Customer, Vehicle
        admin = make_user("Admin")
        customer = Customer.objects.create(full_name="أحمد", phone="07701234567")
        vehicle = Vehicle.objects.create(customer=customer, plate_number="بغداد 12-345")
        facility, zone = make_facility()
        space = make_space(zone, "7")
        now = timezone.now()
        session = sess.register_entry(admin, vehicle, space, now)
        space.refresh_from_db(); self.assertEqual(space.status, S.OCCUPIED)
        fee = sess.preview_fee(session, now + timedelta(minutes=125))
        self.assertEqual(fee, Decimal("30000.00"))
        payment, invoice = pay.pay_and_close(admin, session, fee, now=now + timedelta(minutes=125))
        session.refresh_from_db(); space.refresh_from_db()
        self.assertEqual((session.status, space.status), ("closed", S.AVAILABLE))
        self.assertEqual(invoice.customer, customer)
        actions = set(AuditLog.objects.values_list("action", flat=True))
        self.assertTrue({"ENTRY", "EXIT", "PAYMENT"} <= actions)
        self.assertEqual(vehicle.plate_number, "بغداد12345")


class FailureInjectionTests(Base):
    def test_failure_while_issuing_invoice_rolls_back_whole_settlement(self):
        from unittest import mock
        s = sess.register_entry(self.admin, self.vehicle, self.space, self.now)
        with mock.patch.object(Invoice, "save", side_effect=RuntimeError("db down")):
            with self.assertRaises(RuntimeError):
                pay.pay_and_close(self.admin, s, "20000", now=self.now + timedelta(minutes=90))
        s.refresh_from_db(); self.space.refresh_from_db()
        self.assertEqual((s.status, s.exit_time), ("active", None))
        self.assertEqual(self.space.status, S.OCCUPIED)
        self.assertEqual((Payment.objects.count(), Invoice.objects.count()), (0, 0))
        # the system is still usable afterwards
        pay.pay_and_close(self.admin, s, "20000", now=self.now + timedelta(minutes=90))
        self.assertEqual(Invoice.objects.count(), 1)
