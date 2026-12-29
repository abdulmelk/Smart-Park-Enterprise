import json
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.testing import make_facility, make_space, make_user, make_vehicle
from apps.parking.models import ParkingFacility, ParkingLevel, ParkingSpace, ParkingZone
from apps.parking.services import build_parking_map, set_space_status
from apps.parksessions import services as sess
from apps.payments import services as pay
from apps.reservations import services as resv


class ParkingMapTests(TestCase):
    def setUp(self):
        self.admin = make_user("Admin")
        self.f, self.zone = make_facility()
        self.sp = {n: make_space(self.zone, n) for n in ("1", "2", "3", "4")}
        self.now = timezone.now()

    def info(self, space, user=None):
        self.client.force_login(user or self.admin)
        r = self.client.get(reverse("space_info", args=[space.pk]))
        return r, (json.loads(r.content) if r.status_code == 200 else None)

    def test_structure_mirrors_database_levels_zones_spaces(self):
        lvl2 = ParkingLevel.objects.create(parking_facility=self.f, name="Level 2", level_number=2)
        z2 = ParkingZone.objects.create(parking_level=lvl2, name="Zone B", code="B"); make_space(z2, "7")
        ParkingZone.objects.create(parking_level=lvl2, name="Empty", code="E")
        data = build_parking_map(self.f.pk)
        levels = data["facilities"][0]["levels"]
        self.assertEqual([l["level"].level_number for l in levels], [0, 2])
        self.assertEqual([len(z["tiles"]) for z in levels[0]["zones"]], [4])
        self.assertEqual(sorted(len(z["tiles"]) for z in levels[1]["zones"]), [0, 1])
        self.assertEqual(data["total"], 5)

    def test_statuses_counts_and_plates(self):
        v = make_vehicle(plate="XYZ 9")
        sess.register_entry(self.admin, v, self.sp["1"], self.now)
        set_space_status(self.admin, self.sp["2"], "maintenance")
        v2 = make_vehicle()
        resv.create_reservation(self.admin, v2.customer, v2, self.sp["3"], self.now - timedelta(minutes=1), self.now + timedelta(hours=1), self.now)
        data = build_parking_map()
        self.assertEqual(data["totals"], {"available": 1, "occupied": 1, "reserved": 1, "maintenance": 1})
        tiles = {t["space"].space_number: t for z in data["facilities"][0]["levels"][0]["zones"] for t in z["tiles"]}
        self.assertEqual(tiles["1"]["session"].vehicle.plate_number, "XYZ9")
        self.assertIsNone(tiles["4"]["session"])
        self.client.force_login(self.admin)
        body = self.client.get(reverse("parking_map")).content.decode()
        for cls in ("st-available", "st-occupied", "st-reserved", "st-maintenance"):
            self.assertIn(cls, body)
        self.assertIn("XYZ9", body)

    def test_inactive_spaces_not_counted(self):
        self.sp["4"].is_active = False; self.sp["4"].save()
        self.assertEqual(build_parking_map()["total"], 3)

    def test_info_for_occupied_space_has_real_session_data(self):
        v = make_vehicle(plate="ABC 1")
        s = sess.register_entry(self.admin, v, self.sp["1"], self.now - timedelta(minutes=95))
        r, d = self.info(self.sp["1"])
        rows = dict(d["rows"])
        self.assertEqual(d["status"], "occupied"); self.assertEqual(rows["رقم اللوحة"], "ABC1")
        self.assertEqual(rows["مدة الوقوف"], "1 س 35 د"); self.assertIn(v.customer.full_name, rows["العميل"])
        self.assertEqual(rows["المنطقة"], "Zone A (A)"); self.assertIn(f"#{s.pk}", rows["الجلسة"])
        self.assertIn("20,000", rows["الرسوم"])
        urls = [a["url"] for a in d["actions"]]
        self.assertIn(reverse("session_detail", args=[s.pk]), urls); self.assertIn(reverse("session_exit", args=[s.pk]), urls)

    def test_info_for_available_and_reserved_and_released(self):
        r, d = self.info(self.sp["4"])
        self.assertEqual(d["status"], "available")
        self.assertTrue(any("entry" in a["url"] and f"space={self.sp['4'].pk}" in a["url"] for a in d["actions"]))
        v = make_vehicle()
        resv.create_reservation(self.admin, v.customer, v, self.sp["3"], self.now - timedelta(minutes=1), self.now + timedelta(hours=1), self.now)
        r, d = self.info(self.sp["3"])
        self.assertEqual(d["status"], "reserved"); self.assertIn("حجز", dict(d["rows"]))
        s = sess.register_entry(self.admin, make_vehicle(), self.sp["1"], self.now - timedelta(minutes=70))
        pay.pay_and_close(self.admin, s, "20000", now=self.now)
        r, d = self.info(self.sp["1"])
        self.assertEqual(d["status"], "available")                      # released after payment
        self.assertNotIn("رقم اللوحة", dict(d["rows"]))

    def test_permissions(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("parking_map")).status_code, 302)
        self.assertEqual(self.client.get(reverse("space_info", args=[self.sp["1"].pk])).status_code, 302)
        cashier = make_user("Cashier"); self.client.force_login(cashier)
        self.assertEqual(self.client.get(reverse("parking_map")).status_code, 403)
        self.assertEqual(self.client.get(reverse("space_info", args=[self.sp["1"].pk])).status_code, 403)
        for role in ("Operator", "Manager", "Admin"):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(reverse("parking_map")).status_code, 200, role)
        self.assertEqual(self.client.get(reverse("space_info", args=[999999])).status_code, 404)

    def test_operator_gets_entry_action_but_manager_does_not(self):
        r, d = self.info(self.sp["4"], make_user("Operator"))
        self.assertTrue(any("entry" in a["url"] for a in d["actions"]))
        r, d = self.info(self.sp["4"], make_user("Manager"))
        self.assertFalse(any("entry" in a["url"] for a in d["actions"]))

    def test_empty_facility_and_filter(self):
        f2 = ParkingFacility.objects.create(name="Empty lot", code="EMP")
        self.client.force_login(self.admin)
        body = self.client.get(reverse("parking_map"), {"facility": f2.pk}).content.decode()
        self.assertIn('font-weight:600">Empty lot', body); self.assertNotIn(f'font-weight:600">{self.f.name}', body)   # only the selected facility is drawn
        self.assertEqual(self.client.get(reverse("parking_map"), {"facility": "abc"}).status_code, 200)
