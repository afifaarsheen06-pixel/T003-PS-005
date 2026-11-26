"""Reports (BR-28). Definitions are in DESIGN.md."""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal

from .core import D0, Hospital


def _tbl(headers, rows):
    if not rows:
        return "   (no data)"
    w = [max(len(str(x)) for x in col) for col in zip(headers, *rows)]
    f = lambda r: "   " + "  ".join(str(x).ljust(w[i]) for i, x in enumerate(r))
    return "\n".join([f(headers), f(["-" * n for n in w])] + [f(r) for r in rows])


def utilisation(h: Hospital, frm, to) -> str:
    rows = []
    for doc in h.doctors.values():
        reg = ob = 0
        for (did, d), sl in h.by_day.items():
            if did == doc.id and frm <= d <= to:
                for s in sl:
                    if s.status != "CLOSED":
                        reg += s.kind == "REGULAR"
                        ob += s.kind == "OVERBOOK"
        ap = [a for a in h.appts.values()
              if a.doctor_id == doc.id and a.slot_id and frm <= a.date <= to and a.status != "CANCELLED"]
        att = [a for a in ap if a.status in ("DONE", "IN_CONSULT", "CHECKED_IN")]
        pct = lambda n: f"{(100 * n / reg):.1f}%" if reg else "-"
        rows.append([doc.id, doc.dept, reg, ob, len(ap), pct(len(ap)), len(att), pct(len(att))])
    return "Utilisation (booked & attended vs REGULAR capacity; OVERBOOK can push >100%)\n" + _tbl(
        ["doctor", "dept", "regular", "overbook", "booked", "booked%", "attended", "attended%"], rows)


def noshow_rate(h: Hospital, frm, to) -> str:
    per = defaultdict(lambda: [0, 0])
    for a in h.appts.values():
        if a.slot_id and frm <= a.date <= to and a.status in ("DONE", "IN_CONSULT", "NOSHOW"):
            per[a.doctor_id][0] += 1
            per[a.doctor_id][1] += a.status == "NOSHOW"
    rows = [[k, v[0], v[1], f"{100 * v[1] / v[0]:.1f}%"] for k, v in sorted(per.items())]
    tot = sum(v[0] for v in per.values())
    ns = sum(v[1] for v in per.values())
    if tot:
        rows.append(["ALL", tot, ns, f"{100 * ns / tot:.1f}%"])
    return "No-show rate (no-shows / due appointments that were seen or missed)\n" + _tbl(
        ["doctor", "due", "no-show", "rate"], rows)


def revenue(h: Hospital, frm, to) -> str:
    types = ["CONSULT", "PROCEDURE", "LAB", "PHARMACY", "IMPLANT", "COSMETIC", "ROOM", "REFUND",
             "CANCEL_FEE", "NOSHOW_FORFEIT"]
    by = defaultdict(lambda: defaultdict(Decimal))
    gst = defaultdict(Decimal)
    for d, dept, lt, amt, kind in h.ledger:
        if not frm <= d <= to:
            continue
        if kind == "GST":
            gst[dept] += amt
        else:
            by[dept][lt] += amt
    used = [t for t in types if any(by[d][t] for d in by)]
    rows = []
    for dept in sorted(by):
        rows.append([dept] + [by[dept][t] for t in used] + [sum(by[dept].values(), D0), gst[dept]])
    if rows:
        rows.append(["TOTAL"] + [sum((by[d][t] for d in by), D0) for t in used]
                    + [sum((sum(by[d].values(), D0) for d in by), D0), sum(gst.values(), D0)])
    return "Revenue by department (excl. GST; GST shown separately)\n" + _tbl(["dept"] + used + ["net", "gst"], rows)


def claims(h: Hospital) -> str:
    status = Counter(c.status for c in h.claims.values())
    reasons, amounts = Counter(), defaultdict(Decimal)
    for c in h.claims.values():
        for r in {r for _, r, _ in c.deductions}:
            reasons[r] += 1                                   # claims affected (once per claim)
        for _, r, amt in c.deductions:
            amounts[r] += amt
    rows = [[r, n, amounts[r]] for r, n in reasons.most_common()]
    head = "Claims: " + (", ".join(f"{k}={v}" for k, v in sorted(status.items())) or "none")
    paid = sum((c.amount for c in h.claims.values()), D0)
    return head + f"; insurer payable on settled claims {paid}\nRejection / deduction reasons\n" + _tbl(
        ["reason", "claims", "amount"], rows)
