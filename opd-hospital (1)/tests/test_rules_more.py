import unittest
from datetime import date
from decimal import Decimal as D

from opd.engine import execute
from tests.test_opd import make, run


class More(unittest.TestCase):
    def test_window_rolls_forward(self):                       # BR-02
        h = make()
        run(h, "CLOCK 2026-10-20 08:00")
        self.assertTrue(h.by_day[("D1", date(2026, 11, 19))])   # today+30 now exists (Thu)

    def test_overbook_count_is_20pct(self):                    # BR-03
        h = make()
        sl = h.by_day[("D3", date(2026, 10, 15))]               # 12 regular -> 2 overbook
        self.assertEqual((sum(s.kind == "REGULAR" for s in sl), sum(s.kind == "OVERBOOK" for s in sl)), (12, 2))

    def test_reschedule_atomic_and_releases_old(self):         # BR-27
        h = make("BOOK patient=P1 doctor=D1 date=2026-10-20 time=09:00\nBOOK patient=P5 doctor=D1 date=2026-10-21 time=09:00")
        with self.assertRaises(Exception):                       # target taken -> nothing changes
            run(h, "RESCHEDULE appt=A1 slot=%s" % h.appts["A2"].slot_id)
        self.assertEqual(h.appts["A1"].status, "BOOKED")
        run(h, "RESCHEDULE appt=A1 date=2026-10-22 time=09:00")
        self.assertEqual(h.appts["A1"].status, "CANCELLED")
        self.assertEqual(h.slots[h.appts["A1"].slot_id].status, "FREE")

    def test_doctor_cancel_no_fee_deposit_refunded(self):      # BR-13/14
        h = make("BOOK patient=P1 doctor=D1 date=2026-10-15 time=09:00")
        h.appts["A1"].deposit = D("200")
        run(h, "CLOCK 2026-10-15 08:00")
        out = run(h, "DOCTOR_CANCEL doctor=D1 date=2026-10-15")
        a = h.appts["A1"]
        self.assertEqual((a.status, a.cancel_fee, a.deposit_refund), ("CANCELLED", D(0), D("200")))
        self.assertEqual(len(h.offers["O1"].slot_ids), 3)

    def test_reimbursement_claim(self):                        # BR-24
        h = make("ADD_POLICY id=POL1 start=2026-01-01 end=2026-12-31 si=10000 opd_limit=10000 copay=10\n"
                 "ADD_PATIENT id=P9 name=Ins age=40 category=GENERAL policy=POL1\n"
                 "WALKIN patient=P9 doctor=D3\nNEXT doctor=D3\nCOMPLETE appt=A1\nBILL_ADD appt=A1 item=LAB1\nBILL_FINAL appt=A1")
        self.assertIn("pays Rs810.00", run(h, "CLAIM appt=A1"))
        self.assertEqual(h.policies["POL1"].used, D("810.00"))

    def test_pharmacy_never_discounted_staff(self):            # BR-19
        h = make("WALKIN patient=P3 doctor=D3\nNEXT doctor=D3\nCOMPLETE appt=A1\nBILL_ADD appt=A1 item=PH2")
        run(h, "BILL_FINAL appt=A1")
        ph = [l for l in h.bills["A1"].lines if l.type == "PHARMACY"][0]
        self.assertEqual((ph.disc, ph.gst), (D(0), D("5.00")))

    def test_senior_discount_only_consult(self):               # BR-18
        h = make("WALKIN patient=P4 doctor=D3\nNEXT doctor=D3\nCOMPLETE appt=A1\nBILL_ADD appt=A1 item=LAB1")
        run(h, "BILL_FINAL appt=A1")
        self.assertEqual(h.bills["A1"].total, D("450") + D("400"))

    def test_no_double_booking_same_doctor_day(self):
        h = make("BOOK patient=P1 doctor=D1 date=2026-10-20 time=09:00")
        with self.assertRaises(Exception):
            run(h, "BOOK patient=P1 doctor=D1 date=2026-10-20 time=09:15")

    def test_doctor_on_leave_has_no_slots(self):               # BR-01
        h = make("LEAVE doctor=D1 from=2026-10-20 to=2026-10-21")
        self.assertEqual(h.by_day[("D1", date(2026, 10, 20))], [])
        self.assertEqual(h.by_day[("D1", date(2026, 10, 21))], [])
        self.assertTrue(h.by_day[("D1", date(2026, 10, 22))])

    def test_bad_input_never_crashes_engine(self):
        h = make()
        for line in ["BOOK", "NOPE x=1", "BOOK patient=ZZ doctor=D1 date=bad time=09:00",
                     "ADD_PATIENT id=Q name=x age=abc category=GENERAL", "CLOCK 2026-10-01 00:00"]:
            try:
                execute(h, line)
            except Exception as e:
                from opd.core import OPDError
                self.assertIsInstance(e, (OPDError, ValueError), line)


if __name__ == "__main__":
    unittest.main()
