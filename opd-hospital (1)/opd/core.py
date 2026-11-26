"""Domain model, configuration and shared state for the OPD back-end."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

D = Decimal
D0 = D("0")


def money(x) -> Decimal:
    """Quantise to paise, half-up. All money in the system is Decimal."""
    return D(str(x)).quantize(D("0.01"), ROUND_HALF_UP)


class OPDError(Exception):
    """Business-rule or validation failure. `code` is machine readable, `br` the rule id."""

    def __init__(self, code: str, msg: str, br: str = ""):
        super().__init__(f"{code}: {msg}" + (f" [{br}]" if br else ""))
        self.code, self.br = code, br


@dataclass(frozen=True)
class Config:
    """Every tunable number in the business rules lives here (no magic numbers elsewhere)."""
    slot_lengths: tuple = (10, 15, 20)
    window_days: int = 30            # BR-02 / BR-05
    overbook_pct: int = 20           # BR-03
    same_day_close_h: int = 2        # BR-06
    followup_days: int = 14          # BR-08
    followup_pct: int = 50           # BR-08
    late_grace_min: int = 15         # BR-11
    noshow_limit: int = 3            # BR-12
    noshow_window_days: int = 90     # BR-12
    deposit: Decimal = D("200")      # BR-12
    free_cancel_h: int = 4           # BR-13
    cancel_fee_pct: int = 25         # BR-13 (assumption: spec says "fee charged", no number)
    late_shift_min: int = 20         # BR-15
    senior_priority_age: int = 70    # BR-10
    offers: int = 3                  # BR-14
    categories: tuple = ("GENERAL", "SENIOR", "STAFF", "CORPORATE")


@dataclass
class Session:
    dow: int                      # 0=Mon
    start: time
    end: time
    slot_min: int
    brk: Optional[tuple] = None   # (time, time)


@dataclass
class Doctor:
    id: str
    name: str
    dept: str
    fee: Decimal
    sessions: list = field(default_factory=list)
    leaves: set = field(default_factory=set)


@dataclass
class Patient:
    id: str
    name: str
    age: int
    category: str
    policy_id: Optional[str] = None
    contract: Optional[str] = None
    noshows: list = field(default_factory=list)   # dates


@dataclass
class Contract:
    name: str
    pct: dict          # line type -> discount %, e.g. {"CONSULT": 15, "LAB": 10}


@dataclass
class Policy:
    id: str
    start: date
    end: date
    sum_insured: Decimal
    opd_limit: Decimal
    copay_pct: Decimal
    exclusions: set = field(default_factory=set)     # item codes or line types
    waiting: dict = field(default_factory=dict)      # code/type -> days from start
    initial_wait: int = 0
    room_cap: Optional[Decimal] = None               # per day
    used: Decimal = D0
    opd_used: Decimal = D0
    hold: Decimal = D0                               # reserved by open pre-auths


@dataclass
class Item:
    code: str
    name: str
    type: str          # PROCEDURE LAB PHARMACY IMPLANT COSMETIC ROOM
    price: Decimal
    gst: Decimal = D("12")   # only used for PHARMACY (item slab)
    dept: Optional[str] = None
    daycare: bool = False


@dataclass
class Package:
    code: str
    name: str
    price: Decimal
    items: list        # [(item_code, qty)]
    dept: Optional[str] = None


@dataclass
class Slot:
    id: str
    doctor_id: str
    start: datetime
    end: datetime
    kind: str                       # REGULAR | OVERBOOK
    session_key: tuple              # (doctor_id, date, idx)
    session_start: datetime
    session_end: datetime
    status: str = "FREE"            # FREE | BOOKED | CLOSED
    appt_id: Optional[str] = None


@dataclass
class Appointment:
    id: str
    patient_id: str
    doctor_id: str
    date: date
    slot_id: Optional[str]
    channel: str                    # ONLINE | OFFER | WALKIN | EMERGENCY
    visit_type: str                 # NEW | FOLLOWUP
    status: str = "BOOKED"          # BOOKED CHECKED_IN IN_CONSULT DONE NOSHOW CANCELLED
    checkin: Optional[datetime] = None
    late: bool = False
    token: Optional[int] = None
    deposit: Decimal = D0
    deposit_refund: Decimal = D0
    cancel_fee: Decimal = D0
    cancelled_by: Optional[str] = None


@dataclass
class Offer:
    id: str
    appt_id: str
    patient_id: str
    slot_ids: list
    status: str = "OPEN"


class Hospital:
    def __init__(self, cfg: Config = Config(), now: Optional[datetime] = None):
        self.cfg = cfg
        self.now = now or datetime(2026, 10, 14, 8, 0)
        self.doctors: dict = {}
        self.patients: dict = {}
        self.policies: dict = {}
        self.contracts: dict = {}
        self.items: dict = {}
        self.packages: dict = {}
        self.slots: dict = {}
        self.by_day: dict = {}                 # (doctor_id, date) -> [Slot]
        self.appts: dict = {}
        self.bills: dict = {}                  # appt_id -> Bill
        self.claims: dict = {}                 # appt_id -> Claim
        self.offers: dict = {}
        self.notices: list = []
        self.tokens: dict = defaultdict(int)   # (doctor_id, date) -> last token
        self.ledger: list = []                 # (date, dept, ltype, amount, kind)
        self._ids: dict = defaultdict(int)

    def nid(self, prefix: str) -> str:
        self._ids[prefix] += 1
        return f"{prefix}{self._ids[prefix]}"

    # lookups that raise friendly errors
    def doctor(self, i):
        if i not in self.doctors:
            raise OPDError("NO_DOCTOR", f"unknown doctor {i}")
        return self.doctors[i]

    def patient(self, i):
        if i not in self.patients:
            raise OPDError("NO_PATIENT", f"unknown patient {i}")
        return self.patients[i]

    def appt(self, i):
        if i not in self.appts:
            raise OPDError("NO_APPT", f"unknown appointment {i}")
        return self.appts[i]
