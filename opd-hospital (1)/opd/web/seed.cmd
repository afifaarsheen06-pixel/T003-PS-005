# Starter master data for a fresh hospital (journal is created from this on first start)
ADD_DOCTOR id=D1 name="Dr Rao"  dept=CARDIOLOGY fee=800
ADD_DOCTOR id=D2 name="Dr Iyer" dept=ORTHOPAEDICS fee=1000
ADD_DOCTOR id=D3 name="Dr Nair" dept=GENERAL_MEDICINE fee=500
ROSTER doctor=D1 days=MON,TUE,WED,THU,FRI,SAT start=09:00 end=13:00 slot=15 break=11:00-11:15
ROSTER doctor=D2 days=MON,WED,FRI start=14:00 end=17:00 slot=20
ROSTER doctor=D3 days=MON,TUE,WED,THU,FRI,SAT start=10:00 end=12:00 slot=10
ADD_CONTRACT name=ACME consult=15 lab=10 procedure=5
ADD_POLICY id=POL1 start=2026-01-01 end=2027-12-31 si=50000 opd_limit=20000 copay=10 excl=COSMETIC wait=PR2:90 room_cap=2000
ADD_PATIENT id=P1 name=Ravi   age=45 category=GENERAL   policy=POL1
ADD_PATIENT id=P2 name=Meena  age=72 category=SENIOR
ADD_PATIENT id=P3 name=Arun   age=30 category=STAFF
ADD_PATIENT id=P4 name=Corp1  age=35 category=CORPORATE contract=ACME
ADD_PATIENT id=P5 name=Kiran  age=28 category=GENERAL
ADD_ITEM code=LAB1 name="CBC"          type=LAB       price=400
ADD_ITEM code=LAB2 name="ECG"          type=LAB       price=300
ADD_ITEM code=PH1  name="Atorvastatin" type=PHARMACY  price=250 gst=12
ADD_ITEM code=PH2  name="Cough syrup"  type=PHARMACY  price=100 gst=5
ADD_ITEM code=PR1  name="Angiography"  type=PROCEDURE price=12000 daycare=yes dept=CARDIOLOGY
ADD_ITEM code=PR2  name="Stress test"  type=PROCEDURE price=2500 dept=CARDIOLOGY
ADD_ITEM code=R1   name="Day-care bed" type=ROOM      price=4000 daycare=yes
ADD_ITEM code=CS1  name="Botox"        type=COSMETIC  price=5000 dept=GENERAL_MEDICINE
ADD_PACKAGE code=PKG1 name="Heart check" price=2500 items=LAB1:1,LAB2:1,PR2:1 dept=CARDIOLOGY
