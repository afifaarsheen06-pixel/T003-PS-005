# OPD back-end demo. Run:  python run.py sample/demo.cmd
# Format: VERB key=value ...   Lines starting with '##' are printed as section headings.

## 1. Master data  (today is Wed 2026-10-14)
CLOCK 2026-10-14 08:00
ADD_DOCTOR id=D1 name="Dr Rao"   dept=CARDIOLOGY fee=800
ADD_DOCTOR id=D2 name="Dr Iyer"  dept=ORTHOPAEDICS fee=1000
ADD_DOCTOR id=D3 name="Dr Nair"  dept=GENERAL_MEDICINE fee=500
ROSTER doctor=D1 days=MON,TUE,WED,THU,FRI,SAT start=09:00 end=13:00 slot=15 break=11:00-11:15
ROSTER doctor=D2 days=WED,FRI start=14:00 end=17:00 slot=20
ROSTER doctor=D3 days=MON,TUE,WED,THU,FRI,SAT start=10:00 end=12:00 slot=10
# rejected on purpose: 25-minute slots are not allowed (BR-01)
ROSTER doctor=D3 days=MON start=10:00 end=12:00 slot=25
ADD_CONTRACT name=ACME consult=15 lab=10 procedure=5
ADD_POLICY id=POL1 start=2026-09-20 end=2027-09-19 si=50000 opd_limit=20000 copay=10 excl=COSMETIC wait=PR2:90 room_cap=2000
ADD_PATIENT id=P1 name=Ravi   age=45 category=GENERAL   policy=POL1
ADD_PATIENT id=P2 name=Meena  age=72 category=SENIOR
ADD_PATIENT id=P3 name=Arun   age=30 category=STAFF
ADD_PATIENT id=P4 name=Corp1  age=35 category=CORPORATE contract=ACME
ADD_PATIENT id=P5 name=Kiran  age=28 category=GENERAL
ADD_PATIENT id=P6 name=Sana   age=33 category=GENERAL
ADD_PATIENT id=P7 name=Walker age=50 category=GENERAL
ADD_PATIENT id=P8 name=Emi    age=61 category=GENERAL
ADD_ITEM code=LAB1 name="CBC"             type=LAB       price=400
ADD_ITEM code=LAB2 name="ECG"             type=LAB       price=300
ADD_ITEM code=PH1  name="Atorvastatin"    type=PHARMACY  price=250  gst=12
ADD_ITEM code=PH2  name="Cough syrup"     type=PHARMACY  price=100  gst=5
ADD_ITEM code=PR1  name="Angiography"     type=PROCEDURE price=12000 daycare=yes dept=CARDIOLOGY
ADD_ITEM code=PR2  name="Stress test"     type=PROCEDURE price=2500 dept=CARDIOLOGY
ADD_ITEM code=R1   name="Day-care bed"    type=ROOM      price=4000 daycare=yes
ADD_ITEM code=CS1  name="Botox"           type=COSMETIC  price=5000 dept=GENERAL_MEDICINE
ADD_PACKAGE code=PKG1 name="Heart check"  price=2500 items=LAB1:1,LAB2:1,PR2:1 dept=CARDIOLOGY
SLOTS doctor=D1 date=2026-10-15

## 2. Booking rules (BR-04..08)
BOOK patient=P1 doctor=D1 date=2026-10-15 time=09:00
BOOK patient=P6 doctor=D1 date=2026-10-14 time=09:00
BOOK patient=P6 doctor=D1 date=2026-11-20 time=09:00
BOOK patient=P6 doctor=D1 date=2026-10-15 time=10:00 kind=OVERBOOK
BOOK patient=P4 doctor=D1 date=2026-10-15 time=10:00 kind=OVERBOOK
BOOK patient=P1 doctor=D3 date=2026-10-14 time=10:10
BOOK patient=P2 doctor=D3 date=2026-10-14 time=10:00
BOOK patient=P3 doctor=D3 date=2026-10-14 time=10:20
BOOK patient=P8 doctor=D3 date=2026-10-14 time=10:30
BOOK patient=P5 doctor=D1 date=2026-10-15 time=09:15
BOOK patient=P5 doctor=D3 date=2026-10-15 time=10:00
BOOK patient=P5 doctor=D2 date=2026-10-16 time=14:00
BOOK patient=P3 doctor=D1 date=2026-10-16 time=09:30
BOOK patient=P6 doctor=D1 date=2026-10-16 time=12:45
BOOK patient=P7 doctor=D1 date=2026-10-22 time=09:00


## 3. Day-of queue, 14 Oct (BR-07, 09, 10, 11)
# A3 (slot 10:10) arrives 16 min late and loses slot priority; A4 is 72 so seniors-70+ tier applies
CLOCK 2026-10-14 10:26
CHECKIN appt=A3
CHECKIN appt=A4
CHECKIN appt=A5
CHECKIN appt=A6
WALKIN patient=P7 doctor=D3
EMERGENCY patient=P6 doctor=D3
QUEUE doctor=D3
NEXT doctor=D3
COMPLETE appt=A14
NEXT doctor=D3
COMPLETE appt=A4
NEXT doctor=D3
COMPLETE appt=A5
NEXT doctor=D3
COMPLETE appt=A6
NEXT doctor=D3
COMPLETE appt=A3
NEXT doctor=D3
COMPLETE appt=A13

## 4. Billing and insurance for 14 Oct (BR-16..26)
# Ravi (A3, insured): lab, pharmacy, day-care procedure + bed over the room-rent cap, cosmetic (excluded), stress test (waiting period)
BILL_ADD appt=A3 item=LAB1
BILL_ADD appt=A3 item=PH1 qty=2
BILL_ADD appt=A3 item=PR1
BILL_ADD appt=A3 item=R1
BILL_ADD appt=A3 item=CS1
BILL_ADD appt=A3 item=PR2
PREAUTH appt=A3
BILL_FINAL appt=A3
# Arun (A5, STAFF): 50% consult, 20% lab, package price replaces items, unperformed ECG refunded at list price
BILL_ADD appt=A5 item=LAB1
BILL_ADD appt=A5 item=PH2
BILL_PKG appt=A5 package=PKG1
BILL_SKIP appt=A5 package=PKG1 item=LAB2
BILL_FINAL appt=A5
# Meena (A4, SENIOR 72): 10% consult.  Emergency (A14): full fee.
BILL_FINAL appt=A4
BILL_FINAL appt=A14

## 5. Cancellation, doctor running late, doctor leave (BR-13, 14, 15)  - Fri 16 Oct
CLOCK 2026-10-15 11:00
NOSHOW appt=A7
NOSHOW appt=A8
CLOCK 2026-10-16 08:00
CANCEL appt=A10
CLOCK 2026-10-16 09:20
DOCTOR_LATE doctor=D1 date=2026-10-16 minutes=15
DOCTOR_LATE doctor=D1 date=2026-10-16 minutes=30
LEAVE doctor=D1 from=2026-10-22
ACCEPT_OFFER offer=O1 slot=S9999

## 6. Third no-show -> deposit (BR-12); follow-up pricing (BR-08)
CLOCK 2026-10-16 15:00
NOSHOW appt=A9
BOOK patient=P5 doctor=D1 date=2026-10-20 time=09:00
# day 6 after Ravi's consultation = follow-up (may use OVERBOOK); day 16 = new consultation
BOOK patient=P1 doctor=D3 date=2026-10-20 time=10:50 kind=OVERBOOK
BOOK patient=P1 doctor=D3 date=2026-10-30 time=10:00

## 7. Reports
REPORT kind=utilisation from=2026-10-14 to=2026-10-20
REPORT kind=noshow
REPORT kind=revenue
REPORT kind=claims
