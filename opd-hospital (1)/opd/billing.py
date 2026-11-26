"""Billing: consultation, procedures, lab, pharmacy, packages, discounts, GST, insurance settlement."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from .core import D, D0, Hospital, OPDError, money
from .insurance import CLine, adjudicate
from .scheduling import consult_fee


@dataclass
class Line:
    code: str
    desc: str
    type: str
    qty: int
    unit: Decimal
    dept: str
    daycare: bool = False
    pkg: Optional[str] = None
    pkg_list: Decimal = D0          # list value (qty x list price) for package lines
    gross: Decimal = D0
    disc: Decimal = D0
    base: Decimal = D0
    gst_rate: Decimal = D0
    gst: Decimal = D0
    total: Decimal = D0
    ref: Optional[int] = None       # index of the line a REFUND line reverses


@dataclass
class Bill:
    id: str
    appt_id: str
    raw: list = field(default_factory=list)        # ("ITEM", code, qty) | ("PKG", code, 1)
    skipped: set = field(default_factory=set)      # (pkg_code, item_code)
    lines: list = field(default_factory=list)
    status: str = "OPEN"
    subtotal: Decimal = D0
    discount: Decimal = D0
    gst: Decimal = D0
    total: Decimal = D0
    insurer: Decimal = D0
    deposit_applied: Decimal = D0
    patient_pay: Decimal = D0


@dataclass
class Claim:
    id: str
    appt_id: str
    policy_id: str
    kind: str                        # CASHLESS | REIMBURSEMENT
    stage: str = "PREAUTH"           # PREAUTH | SETTLED | REIMBURSED
    status: str = "REJECTED"         # APPROVED | PARTIAL | REJECTED
    preauth_amount: Decimal = D0
    hold: Decimal = D0
    amount: Decimal = D0             # insurer's final payment
    copay: Decimal = D0
    deductions: list = field(default_factory=list)


GST_EXEMPT = {"CONSULT", "LAB", "PROCEDURE", "ROOM", "REFUND"}


def gst_rate(ltype: str, item_gst) -> Decimal:
    """BR-20."""
    if ltype in GST_EXEMPT:
        return D0
    if ltype in ("IMPLANT", "COSMETIC"):
        return D(18)
    return D(item_gst if item_gst is not None else 12)      # PHARMACY: item slab


def disc_rate(h: Hospital, p, ltype: str) -> Decimal:
    """BR-18/19: never on pharmacy (nor packages - handled by caller)."""
    if ltype in ("PHARMACY", "REFUND"):
        return D0
    if p.category == "SENIOR":
        return D(10) if ltype == "CONSULT" else D0
    if p.category == "STAFF":
        return {"CONSULT": D(50), "LAB": D(20)}.get(ltype, D0)
    if p.category == "CORPORATE":
        c = h.contracts.get(p.contract)
        return D(c.pct.get(ltype, 0)) if c else D0
    return D0


def _mk(h, p, code, desc, ltype, qty, unit, dept, daycare=False, gstpct=None,
        pkg=None, gross=None, pkg_list=D0) -> Line:
    gross = money(unit * qty) if gross is None else gross
    dr = D0 if pkg else disc_rate(h, p, ltype)
    disc = money(gross * dr / 100)
    base = gross - disc
    gr = gst_rate(ltype, gstpct)
    gst = money(base * gr / 100)
    return Line(code, desc, ltype, qty, unit, dept, daycare, pkg, pkg_list, gross, disc, base, gr, gst, base + gst)


def get_bill(h: Hospital, a) -> Bill:
    if a.id not in h.bills:
        h.bills[a.id] = Bill(h.nid("B"), a.id)
    return h.bills[a.id]


def recompute(h: Hospital, bill: Bill) -> Bill:
    a = h.appts[bill.appt_id]
    p, doc = h.patients[a.patient_id], h.doctors[a.doctor_id]
    lines = []
    desc = "Consultation (follow-up 50%)" if a.visit_type == "FOLLOWUP" else "Consultation"
    lines.append(_mk(h, p, "CONSULT", desc, "CONSULT", 1, consult_fee(h, a), doc.dept))   # BR-21: follow-up first,
    for kind, code, qty in bill.raw:                                                        # then category discount
        if kind == "ITEM":
            it = h.items[code]
            lines.append(_mk(h, p, it.code, it.name, it.type, qty, it.price, it.dept or doc.dept,
                             it.daycare, gstpct=it.gst))
        else:
            pk = h.packages[code]
            lists = [(h.items[c], q, h.items[c].price * q) for c, q in pk.items]
            tot = sum(v for _, _, v in lists)
            left = pk.price
            for n, (it, q, v) in enumerate(lists):                 # BR-16: package price replaces item prices
                share = left if n == len(lists) - 1 else money(pk.price * v / tot)
                left -= share
                lines.append(_mk(h, p, it.code, f"[{pk.code}] {it.name}", it.type, q, money(share / q),
                                 it.dept or pk.dept or doc.dept, it.daycare, gstpct=it.gst,
                                 pkg=pk.code, gross=share, pkg_list=money(v)))
    # BR-17: unperformed package item refunded at list price (capped at the package price)
    for pk_code in {r[1] for r in bill.raw if r[0] == "PKG"}:
        remaining = h.packages[pk_code].price
        for i, l in list(enumerate(lines)):
            if l.pkg == pk_code and (pk_code, l.code) in bill.skipped:
                r = min(l.pkg_list, remaining)
                if r <= 0:
                    continue
                tax = min(l.gst, money(r * l.gst_rate / 100))
                lines.append(Line(l.code, f"Refund unperformed {l.code} at list price", "REFUND", 1, -r, l.dept,
                                  gross=-r, base=-r, gst=-tax, total=-r - tax, ref=i, pkg=pk_code,
                                  gst_rate=l.gst_rate))
                remaining -= r
    bill.lines = lines
    bill.subtotal = sum((l.gross for l in lines), D0)
    bill.discount = sum((l.disc for l in lines), D0)
    bill.gst = sum((l.gst for l in lines), D0)
    bill.total = sum((l.total for l in lines), D0)
    return bill


def claim_lines(bill: Bill) -> list:
    out = []
    for i, l in enumerate(bill.lines):
        if l.type == "REFUND":
            continue
        eff = l.total + sum((r.total for r in bill.lines if r.ref == i), D0)
        out.append(CLine(l.code, l.type, eff, l.unit if l.type == "ROOM" else D0, l.daycare))
    return out


# --------------------------------------------------------------------------- bill building
def add_item(h, a, code, qty):
    if code not in h.items:
        raise OPDError("NO_ITEM", f"unknown item {code}")
    bill = _open(h, a)
    bill.raw.append(("ITEM", code, int(qty)))
    return recompute(h, bill)


def add_package(h, a, code):
    if code not in h.packages:
        raise OPDError("NO_PACKAGE", f"unknown package {code}")
    bill = _open(h, a)
    if any(r[:2] == ("PKG", code) for r in bill.raw):
        raise OPDError("DUP_PACKAGE", f"{code} already on bill")
    bill.raw.append(("PKG", code, 1))
    return recompute(h, bill)


def skip_package_item(h, a, pk, code):
    bill = _open(h, a)
    if not any(r[:2] == ("PKG", pk) for r in bill.raw):
        raise OPDError("NO_PACKAGE", f"{pk} not on bill")
    if code not in [c for c, _ in h.packages[pk].items]:
        raise OPDError("NO_ITEM", f"{code} not in package {pk}")
    bill.skipped.add((pk, code))
    return recompute(h, bill)


def _open(h, a) -> Bill:
    if a.status in ("CANCELLED", "NOSHOW"):
        raise OPDError("BAD_STATE", f"{a.id} is {a.status}")
    bill = get_bill(h, a)
    if bill.status != "OPEN":
        raise OPDError("BILL_FINAL", f"bill {bill.id} already final")
    return bill


# --------------------------------------------------------------------------- insurance flow
def preauth(h: Hospital, a) -> Claim:
    """BR-24: cashless pre-auth on the current estimate; reserves (holds) the approved amount."""
    p = h.patients[a.patient_id]
    if not p.policy_id:
        raise OPDError("NO_POLICY", f"{p.id} has no insurance policy")
    pol = h.policies[p.policy_id]
    bill = recompute(h, _open(h, a))
    old = h.claims.get(a.id)
    if old and old.stage != "PREAUTH":
        raise OPDError("CLAIM_CLOSED", f"claim {old.id} already {old.stage}")
    own = old.hold if old else D0
    res = adjudicate(pol, claim_lines(bill), a.date, own_hold=own)
    pol.hold -= own
    c = old or Claim(h.nid("C"), a.id, pol.id, "CASHLESS")
    c.status, c.preauth_amount, c.deductions = res.status, res.payable, res.deductions
    c.hold = res.payable if res.status != "REJECTED" else D0
    c.copay = res.copay
    pol.hold += c.hold
    h.claims[a.id] = c
    return c


def finalise(h: Hospital, a) -> Bill:
    if a.status != "DONE":
        raise OPDError("BAD_STATE", f"{a.id} is {a.status}; consultation must be DONE before final billing")
    bill = recompute(h, _open(h, a))
    p, doc = h.patients[a.patient_id], h.doctors[a.doctor_id]
    c = h.claims.get(a.id)
    insurer = D0
    if c and c.kind == "CASHLESS" and c.stage == "PREAUTH" and c.status != "REJECTED":
        pol = h.policies[c.policy_id]
        res = adjudicate(pol, claim_lines(bill), a.date, own_hold=c.hold)
        insurer = min(res.payable, c.preauth_amount)                     # settlement capped at pre-auth
        ded = list(res.deductions)
        if res.payable > insurer:
            ded.append(("*", "PREAUTH_CAP", res.payable - insurer))
        pol.hold -= c.hold
        pol.used += insurer
        pol.opd_used += insurer
        c.hold, c.amount, c.copay, c.deductions, c.stage = D0, insurer, res.copay, ded, "SETTLED"
        c.status = "REJECTED" if insurer <= 0 else ("PARTIAL" if ded else "APPROVED")
    share = bill.total - insurer
    applied = min(a.deposit, share)                                       # BR-26
    a.deposit_refund = a.deposit - applied
    bill.insurer, bill.deposit_applied, bill.patient_pay = insurer, applied, share - applied
    bill.status = "FINAL"
    for l in bill.lines:
        if l.base:
            h.ledger.append((h.now.date(), l.dept, l.type if l.type != "REFUND" else "REFUND", l.base, "BILL"))
        if l.gst:
            h.ledger.append((h.now.date(), l.dept, "GST", l.gst, "GST"))
    return bill


def reimburse(h: Hospital, a) -> Claim:
    """Reimbursement claim on a finalised bill (patient paid in full)."""
    p = h.patients[a.patient_id]
    bill = h.bills.get(a.id)
    if not p.policy_id:
        raise OPDError("NO_POLICY", f"{p.id} has no insurance policy")
    if not bill or bill.status != "FINAL":
        raise OPDError("BILL_NOT_FINAL", "finalise the bill before filing a reimbursement claim")
    old = h.claims.get(a.id)
    if old:
        raise OPDError("CLAIM_EXISTS", f"claim {old.id} already {old.stage}/{old.status}")
    pol = h.policies[p.policy_id]
    res = adjudicate(pol, claim_lines(bill), a.date)
    pol.used += res.payable
    pol.opd_used += res.payable
    c = Claim(h.nid("C"), a.id, pol.id, "REIMBURSEMENT", "REIMBURSED", res.status,
              D0, D0, res.payable, res.copay, res.deductions)
    h.claims[a.id] = c
    return c


def render(h: Hospital, bill: Bill) -> str:
    out = [f"Bill {bill.id} for {bill.appt_id} [{bill.status}]"]
    for l in bill.lines:
        out.append(f"   {l.code:<8} {l.desc[:34]:<34} {l.type:<9} gross {l.gross:>9} disc {l.disc:>7} gst {l.gst:>7} = {l.total:>9}")
    out.append(f"   subtotal {bill.subtotal}  discount {bill.discount}  gst {bill.gst}  TOTAL {bill.total}")
    if bill.status == "FINAL":
        out.append(f"   insurer {bill.insurer}  deposit adjusted {bill.deposit_applied}  PATIENT PAYS {bill.patient_pay}")
    return "\n".join(out)
