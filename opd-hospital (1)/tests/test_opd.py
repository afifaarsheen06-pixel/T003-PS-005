import unittest
from datetime import date
from decimal import Decimal as D

from opd.core import Hospital
from opd.engine import run_lines, execute
from opd.insurance import CLine, adjudicate
from opd.core import Policy

BASE = """
ADD_DOCTOR id=D1 name=A dept=CARDIO fee=800
ADD_DOCTOR id=D3 name=C dept=GEN fee=500
ROSTER doctor=D1 days=MON,TUE,WED,THU,FRI,SAT start=09:00 end=13:00 slot=15 break=11:00-11:15
ROSTER doctor=D3 days=MON,TUE,WED,THU,FRI,SAT start=10:00 end=12:00 slot=10
ADD_CONTRACT name=ACME consult=15 lab=10
ADD_PATIENT id=P1 name=Gen age=40 category=GENERAL
ADD_PATIENT id=P2 name=Corp age=35 category=CORPORATE contract=ACME
ADD_PATIENT id=P3 name=Staff age=30 category=STAFF
ADD_PATIENT id=P4 name=Old age=75 category=SENIOR
ADD_PATIENT id=P5 name=Late age=30 category=GENERAL
ADD_ITEM code=LAB1 name=CBC type=LAB price=400
ADD_ITEM code=LAB2 name=ECG type=LAB price=300
ADD_ITEM code=PH2 name=Syrup type=PHARMACY price=100 gst=5
ADD_ITEM code=PR2 name=Stress type=PROCEDURE price=2500
ADD_PACKAGE code=PKG1 name=Check price=2500 items=LAB1:1,LAB2:1,PR2:1
"""


def make(extra=""):
    h = Hospital()
    out = []
    run_lines(h, (BASE + extra).strip().splitlines(), out.append)
    assert not [o for o in out if "ERROR" in o], out
    return h


def run(h, line):
    return execute(h, line)


class T(unittest.TestCase):
    def test_slot_generation(self):                        # BR-01, BR-03
        h = make()
        sl = h.by_day[("D1", date(2026, 10, 15))]
        reg = [s for s in sl if s.kind == "REGULAR"]
        ob = [s for s in sl if s.kind == "OVERBOOK"]
        self.assertEqual((len(reg), len(ob)), (15, 3))      # 9-11 + 11:15-13, floor(20%)
        self.assertEqual(max(s.end for s in sl).hour, 13)
        self.assertFalse([s for s in sl if s.start.hour == 11 and s.start.minute == 0])   # break removed
        self.assertEqual(h.by_day[("D1", date(2026, 10, 18))], [])                      # Sunday: no roster

    def test_window_30_days(self):                         # BR-02/05
        h = make()
        self.assertTrue(h.by_day[("D1", date(2026, 11, 13))])       # today+30 exists (Fri)
        self.assertNotIn(("D1", date(2026, 11, 14)), h.by_day)      # today+31 does not

    def test_leave_removes_slots_and_offers(self):          # BR-01, BR-14
        h = make("BOOK patient=P1 doctor=D1 date=2026-10-22 time=09:00")
        out = run(h, "LEAVE doctor=D1 from=2026-10-22")
        self.assertEqual(h.by_day[("D1", date(2026, 10, 22))], [])
        o = h.offers["O1"]
        self.assertEqual(len(o.slot_ids), 3)
        self.assertEqual(len({h.slots[s].session_key for s in o.slot_ids}), 3)
        self.assertTrue(all(h.slots[s].start.date() > date(2026, 10, 22) for s in o.slot_ids))
        self.assertEqual(h.appts["A1"].status, "CANCELLED")

    def test_overbook_rules(self):                          # BR-04
        h = make()
        with self.assertRaises(Exception):
            run(h, "BOOK patient=P1 doctor=D1 date=2026-10-15 time=10:00 kind=OVERBOOK")
        self.assertIn("OVERBOOK", run(h, "BOOK patient=P2 doctor=D1 date=2026-10-15 time=10:00 kind=OVERBOOK"))

    def test_same_day_closure(self):                        # BR-06
        h = make()
        with self.assertRaises(Exception) as c:
            run(h, "BOOK patient=P1 doctor=D1 date=2026-10-14 time=09:15")
        self.assertIn("SAME_DAY_CLOSED", str(c.exception))
        run(h, "BOOK patient=P1 doctor=D3 date=2026-10-14 time=10:10")      # 10:00 session, 08:00 now: still open

    def test_followup_day14_vs_15(self):                    # BR-08
        h = make("WALKIN patient=P1 doctor=D3\nNEXT doctor=D3\nCOMPLETE appt=A1")
        self.assertIn("FOLLOWUP", run(h, "BOOK patient=P1 doctor=D3 date=2026-10-28 time=10:00"))
        self.assertIn("[NEW]", run(h, "BOOK patient=P1 doctor=D3 date=2026-10-29 time=10:00"))
        run(h, "BILL_FINAL appt=A1")
        self.assertEqual(h.bills["A1"].total, D("500"))

    def test_queue_priority(self):                          # BR-09/10/11
        h = make("""
BOOK patient=P1 doctor=D3 date=2026-10-14 time=10:00
BOOK patient=P4 doctor=D3 date=2026-10-14 time=10:10
BOOK patient=P5 doctor=D3 date=2026-10-14 time=10:20
BOOK patient=P3 doctor=D3 date=2026-10-14 time=10:30
CLOCK 2026-10-14 10:40
CHECKIN appt=A1
CHECKIN appt=A2
CHECKIN appt=A3
CHECKIN appt=A4
EMERGENCY patient=P2 doctor=D3
""")
        # A1 (10:00) and A2 senior; at 10:40 A1 is 40m late, A3 (10:20) is 20m late, A4 (10:30) on time
        order = [a.id for a in __import__("opd.scheduling", fromlist=["x"]).queue_order(h, "D3", date(2026, 10, 14))]
        self.assertEqual(order, ["A5", "A2", "A4", "A1", "A3"])      # emergency, senior70+, on-time booked, then late by check-in

    def test_noshow_deposit_adjusted_on_bill(self):         # BR-12, BR-26
        h = make()
        h.patients["P1"].noshows = [date(2026, 9, 1), date(2026, 9, 10), date(2026, 9, 20)]
        self.assertIn("DEPOSIT Rs200", run(h, "BOOK patient=P1 doctor=D3 date=2026-10-14 time=10:00"))
        run(h, "CLOCK 2026-10-14 10:00\nCHECKIN appt=A1".split("\n")[0])
        run(h, "CHECKIN appt=A1"); run(h, "NEXT doctor=D3"); run(h, "COMPLETE appt=A1"); run(h, "BILL_FINAL appt=A1")
        b = h.bills["A1"]
        self.assertEqual((b.deposit_applied, b.patient_pay), (D("200"), D("300")))

    def test_noshow_older_than_90_days_ignored(self):       # BR-12
        h = make()
        h.patients["P1"].noshows = [date(2026, 5, 1), date(2026, 5, 2), date(2026, 5, 3)]
        self.assertNotIn("DEPOSIT", run(h, "BOOK patient=P1 doctor=D3 date=2026-10-14 time=10:00"))

    def test_cancellation_fee_window(self):                 # BR-13
        h = make("BOOK patient=P1 doctor=D1 date=2026-10-15 time=09:00\nBOOK patient=P5 doctor=D1 date=2026-10-15 time=09:15")
        run(h, "CLOCK 2026-10-15 04:00")                    # 5h before -> free
        self.assertIn("no fee", run(h, "CANCEL appt=A1"))
        run(h, "CLOCK 2026-10-15 05:30")                    # 3h45m before 09:15 -> fee 25% of 800
        self.assertIn("fee Rs200", run(h, "CANCEL appt=A2"))

    def test_doctor_late_crossing_moves_to_overbook(self):  # BR-15
        h = make("BOOK patient=P1 doctor=D1 date=2026-10-15 time=12:45")
        run(h, "CLOCK 2026-10-15 09:00")
        run(h, "DOCTOR_LATE doctor=D1 date=2026-10-15 minutes=30")
        a = h.appts["A1"]; s = h.slots[a.slot_id]
        self.assertEqual(a.status, "BOOKED")
        self.assertEqual(s.kind, "OVERBOOK")
        self.assertLessEqual(s.end, s.session_end)

    def test_doctor_late_under_threshold_no_shift(self):    # BR-15
        h = make()
        before = [s.start for s in h.by_day[("D1", date(2026, 10, 15))]]
        run(h, "CLOCK 2026-10-15 09:00"); run(h, "DOCTOR_LATE doctor=D1 date=2026-10-15 minutes=19")
        self.assertEqual(before, [s.start for s in h.by_day[("D1", date(2026, 10, 15))]])

    def test_discounts_package_refund_gst(self):            # BR-16..21
        h = make("WALKIN patient=P3 doctor=D3\nNEXT doctor=D3\nCOMPLETE appt=A1\nBILL_ADD appt=A1 item=LAB1\n"
                 "BILL_ADD appt=A1 item=PH2\nBILL_PKG appt=A1 package=PKG1\nBILL_SKIP appt=A1 package=PKG1 item=LAB2")
        run(h, "BILL_FINAL appt=A1")
        b = h.bills["A1"]
        # consult 250 + CBC 320 + syrup 105 (5% GST, no discount) + package 2500 - ECG refund 300
        self.assertEqual(b.total, D("2875.00"))
        self.assertEqual(b.gst, D("5.00"))
        self.assertTrue(all(l.disc == 0 for l in b.lines if l.pkg or l.type == "PHARMACY"))

    def test_corporate_contract(self):                      # BR-18
        h = make("BOOK patient=P2 doctor=D3 date=2026-10-14 time=10:00\nCLOCK 2026-10-14 10:00\nCHECKIN appt=A1\n"
                 "NEXT doctor=D3\nCOMPLETE appt=A1\nBILL_ADD appt=A1 item=LAB1")
        run(h, "BILL_FINAL appt=A1")
        self.assertEqual(h.bills["A1"].total, D("425") + D("360"))      # 15% consult, 10% lab

    def test_adjudication_formula(self):                    # BR-22
        pol = Policy("X", date(2026, 1, 1), date(2026, 12, 31), D(6000), D(8000), D(20))
        r = adjudicate(pol, [CLine("A", "LAB", D(10000)), CLine("B", "COSMETIC", D(4000))], date(2026, 10, 14))
        self.assertEqual((r.eligible, r.base, r.copay, r.payable), (D(14000), D(6000), D("1200.00"), D("4800.00")))
        pol.exclusions = {"B"}                                                 # exclusions removed first
        r = adjudicate(pol, [CLine("A", "LAB", D(10000)), CLine("B", "COSMETIC", D(4000))], date(2026, 10, 14))
        self.assertEqual(r.eligible, D(10000))
        self.assertIn("EXCLUDED", r.reasons)

    def test_room_rent_cap_proportional(self):              # BR-23
        pol = Policy("X", date(2026, 1, 1), date(2026, 12, 31), D(50000), D(50000), D(0), room_cap=D(2000))
        r = adjudicate(pol, [CLine("R", "ROOM", D(4000), D(4000), True), CLine("P", "PROCEDURE", D(12000), D0 if False else D(0), True)],
                       date(2026, 10, 14))
        self.assertEqual(r.eligible, D(8000))                                  # both scaled to 50%

    def test_waiting_period_and_inactive(self):             # BR-25
        pol = Policy("X", date(2026, 9, 20), date(2027, 9, 19), D(5000), D(5000), D(0), waiting={"PR2": 90})
        r = adjudicate(pol, [CLine("PR2", "PROCEDURE", D(2500)), CLine("L", "LAB", D(400))], date(2026, 10, 14))
        self.assertEqual((r.eligible, r.reasons), (D(400), ["WAITING_PERIOD"]))
        r = adjudicate(pol, [CLine("L", "LAB", D(400))], date(2028, 1, 1))
        self.assertEqual((r.payable, r.reasons), (D(0), ["POLICY_INACTIVE"]))

    def test_preauth_hold_and_cap(self):                    # BR-24
        h = make("ADD_POLICY id=POL1 start=2026-01-01 end=2026-12-31 si=10000 opd_limit=10000 copay=10\n"
                 "ADD_PATIENT id=P9 name=Ins age=40 category=GENERAL policy=POL1\n"
                 "WALKIN patient=P9 doctor=D3\nNEXT doctor=D3\nCOMPLETE appt=A1\nBILL_ADD appt=A1 item=LAB1\nPREAUTH appt=A1\n"
                 "BILL_ADD appt=A1 item=PR2")
        self.assertEqual(h.policies["POL1"].hold, D("810.00"))                  # 90% of (500+400)
        run(h, "BILL_FINAL appt=A1")
        self.assertEqual(h.bills["A1"].insurer, D("810.00"))                    # capped at pre-auth
        self.assertEqual(h.policies["POL1"].hold, D(0))
        self.assertEqual(h.policies["POL1"].used, D("810.00"))
        self.assertIn("PREAUTH_CAP", [r for _, r, _ in h.claims["A1"].deductions])


from opd.core import D0  # noqa: E402

if __name__ == "__main__":
    unittest.main()
