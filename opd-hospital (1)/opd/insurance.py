"""Pure claim adjudication (BR-22..BR-25). No hospital state is mutated here."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .core import D0, money, Policy


@dataclass
class CLine:
    code: str
    type: str
    amount: Decimal          # effective line total (net of discount, incl. GST, net of refunds)
    unit: Decimal = D0       # daily rate for ROOM lines
    daycare: bool = False


@dataclass
class Adjudication:
    billed: Decimal = D0
    deductions: list = field(default_factory=list)   # (code, reason, amount)
    eligible: Decimal = D0
    base: Decimal = D0
    copay: Decimal = D0
    payable: Decimal = D0
    status: str = "REJECTED"

    @property
    def reasons(self):
        return sorted({r for _, r, _ in self.deductions})


def adjudicate(pol: Policy, lines: list, svc: date, own_hold: Decimal = D0) -> Adjudication:
    """
    Order (BR-22):
      1. remove exclusions / waiting-period / inactive-policy lines
      2. room-rent cap scales day-care charges proportionally (BR-23)
      3. covered base = min(eligible, remaining SI, remaining OPD sub-limit)
      4. co-pay taken off that base; insurer pays the rest
    """
    res = Adjudication(billed=sum((l.amount for l in lines), D0))
    amt = [l.amount if l.amount > 0 else D0 for l in lines]

    def reject(i, reason):
        if amt[i] > 0:
            res.deductions.append((lines[i].code, reason, amt[i]))
            amt[i] = D0

    if not (pol.start <= svc <= pol.end):
        for i in range(len(lines)):
            reject(i, "POLICY_INACTIVE")
    elif svc < pol.start + timedelta(days=pol.initial_wait):
        for i in range(len(lines)):
            reject(i, "WAITING_PERIOD_INITIAL")
    else:
        for i, l in enumerate(lines):
            if l.code in pol.exclusions or l.type in pol.exclusions:
                reject(i, "EXCLUDED")
                continue
            wait = pol.waiting.get(l.code, pol.waiting.get(l.type))
            if wait and svc < pol.start + timedelta(days=wait):
                reject(i, "WAITING_PERIOD")

    rooms = [l for i, l in enumerate(lines) if l.type == "ROOM" and amt[i] > 0]
    if pol.room_cap is not None and rooms:
        ratio = min(Decimal(1), min(pol.room_cap / r.unit for r in rooms if r.unit > 0))
        if ratio < 1:
            for i, l in enumerate(lines):
                if amt[i] > 0 and (l.type == "ROOM" or l.daycare):
                    cut = money(amt[i] * (1 - ratio))
                    res.deductions.append((l.code, "ROOM_RENT_CAP", cut))
                    amt[i] -= cut

    res.eligible = sum(amt, D0)
    other = pol.hold - own_hold
    rem_si = max(D0, pol.sum_insured - pol.used - other)
    rem_opd = max(D0, pol.opd_limit - pol.opd_used - other)
    res.base = min(res.eligible, rem_si, rem_opd)
    if res.base < res.eligible:
        res.deductions.append(("*", "SUM_INSURED_EXHAUSTED" if rem_si <= rem_opd else "OPD_SUBLIMIT",
                               res.eligible - res.base))
    res.copay = money(res.base * pol.copay_pct / 100)
    res.payable = res.base - res.copay
    if res.payable <= 0:
        res.status = "REJECTED"
    elif res.deductions:
        res.status = "PARTIAL"
    else:
        res.status = "APPROVED"
    return res
