"""Command-file interpreter. One command per line: VERB key=value ...  ('#' starts a comment)."""
from __future__ import annotations

import shlex
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from . import billing, reports, scheduling as sch
from .core import (Config, Contract, Doctor, Hospital, Item, OPDError, Package, Patient,
                   Policy, Session, D, D0)

DAYS = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}
HANDLERS = {}


def cmd(name):
    def deco(fn):
        HANDLERS[name] = fn
        return fn
    return deco


# ------------------------------------------------------------------ parsing helpers
def need(kw, *keys):
    miss = [k for k in keys if k not in kw]
    if miss:
        raise OPDError("MISSING_ARG", "missing " + ", ".join(miss))
    return [kw[k] for k in keys]


def pdate(s):
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise OPDError("BAD_DATE", f"{s!r} is not YYYY-MM-DD")


def ptime(s):
    try:
        return time.fromisoformat(s)
    except ValueError:
        raise OPDError("BAD_TIME", f"{s!r} is not HH:MM")


def pdec(s):
    try:
        return D(s)
    except InvalidOperation:
        raise OPDError("BAD_NUMBER", f"{s!r} is not a number")


def pmap(s, conv=str):
    """'A:1,B:2' -> {'A': 1, 'B': 2}"""
    out = {}
    for part in filter(None, (s or "").split(",")):
        k, _, v = part.partition(":")
        out[k.strip().upper()] = conv(v) if v else None
    return out


def resolve_slot(h, kw, doc):
    if "slot" in kw:
        if kw["slot"] not in h.slots:
            raise OPDError("NO_SLOT", f"unknown slot {kw['slot']}")
        return h.slots[kw["slot"]]
    d, t = pdate(need(kw, "date")[0]), ptime(need(kw, "time")[0])
    c = [s for s in h.by_day.get((doc.id, d), []) if s.status == "FREE" and s.start.time() == t]
    if "kind" in kw:
        c = [s for s in c if s.kind == kw["kind"].upper()]
    if not c:
        raise OPDError("NO_SLOT", f"no free slot for {doc.id} on {d} at {t:%H:%M}")
    return sorted(c, key=lambda s: s.kind == "OVERBOOK")[0]


def fmt_slot(s):
    return f"{s.id} {s.start:%a %d-%b %H:%M}-{s.end:%H:%M} {s.kind}"


# ------------------------------------------------------------------ master data
@cmd("CLOCK")
def _clock(h, pos, kw):
    if len(pos) < 2:
        raise OPDError("MISSING_ARG", "CLOCK <date> <HH:MM>")
    new = datetime.combine(pdate(pos[0]), ptime(pos[1]))
    if new < h.now:
        raise OPDError("CLOCK_BACK", "clock cannot move backwards")
    h.now = new
    sch.ensure_window(h)                      # BR-02 rolling window
    return f"now {h.now:%a %Y-%m-%d %H:%M}"


@cmd("ADD_DOCTOR")
def _add_doctor(h, pos, kw):
    i, name, dept, fee = need(kw, "id", "name", "dept", "fee")
    if i in h.doctors:
        raise OPDError("DUPLICATE", f"doctor {i} exists")
    h.doctors[i] = Doctor(i, name, dept.upper(), pdec(fee))
    return f"doctor {i} {name} ({dept.upper()}) fee {pdec(fee)}"


@cmd("ROSTER")
def _roster(h, pos, kw):
    did, days, st, en, sl = need(kw, "doctor", "days", "start", "end", "slot")
    doc = h.doctor(did)
    st, en, sl = ptime(st), ptime(en), int(sl)
    if sl not in h.cfg.slot_lengths:
        raise OPDError("BAD_SLOT_LEN", f"slot length must be one of {h.cfg.slot_lengths}", "BR-01")
    if st >= en:
        raise OPDError("BAD_ROSTER", "start must be before end")
    brk = None
    if "break" in kw:
        a, _, b = kw["break"].partition("-")
        brk = (ptime(a), ptime(b))
        if not (st <= brk[0] < brk[1] <= en):
            raise OPDError("BAD_BREAK", "break must lie inside the roster")
    for dn in days.upper().split(","):
        if dn not in DAYS:
            raise OPDError("BAD_DAY", dn)
        for s in doc.sessions:
            if s.dow == DAYS[dn] and not (en <= s.start or st >= s.end):
                raise OPDError("ROSTER_OVERLAP", f"{dn} overlaps an existing session")
        doc.sessions.append(Session(DAYS[dn], st, en, sl, brk))
    sch.regen_doctor(h, doc)
    n = sum(1 for (i, d), sl_ in h.by_day.items() if i == doc.id for s in sl_ if s.status == "FREE")
    return f"{doc.id} roster {days.upper()} {st:%H:%M}-{en:%H:%M} slot={sl}m; {n} free slots in window"


@cmd("LEAVE")
def _leave(h, pos, kw):
    did, frm = need(kw, "doctor", "from")
    doc = h.doctor(did)
    a, b = pdate(frm), pdate(kw.get("to", frm))
    days = [a + timedelta(days=i) for i in range((b - a).days + 1)]
    doc.leaves.update(days)                   # add first so rebooking offers skip leave days
    msgs = []
    for d in days:
        msgs += sch.doctor_cancel_session(h, doc, d)
    sch.regen_doctor(h, doc)
    return f"{doc.id} on leave {a}..{b}" + "".join(f"\n      {m}" for m in msgs)


@cmd("ADD_PATIENT")
def _add_patient(h, pos, kw):
    i, name, age, cat = need(kw, "id", "name", "age", "category")
    cat = cat.upper()
    if cat not in h.cfg.categories:
        raise OPDError("BAD_CATEGORY", f"category must be one of {h.cfg.categories}")
    if i in h.patients:
        raise OPDError("DUPLICATE", f"patient {i} exists")
    pol = kw.get("policy")
    if pol and pol not in h.policies:
        raise OPDError("NO_POLICY", f"unknown policy {pol}")
    if cat == "CORPORATE" and kw.get("contract") and kw["contract"] not in h.contracts:
        raise OPDError("NO_CONTRACT", f"unknown contract {kw['contract']}")
    h.patients[i] = Patient(i, name, int(age), cat, pol, kw.get("contract"))
    return f"patient {i} {name}, {age}y, {cat}" + (f", policy {pol}" if pol else "")


@cmd("ADD_CONTRACT")
def _add_contract(h, pos, kw):
    (name,) = need(kw, "name")
    pct = {k: v for k, v in (("CONSULT", kw.get("consult")), ("LAB", kw.get("lab")),
                             ("PROCEDURE", kw.get("procedure"))) if v is not None}
    h.contracts[name] = Contract(name, {k: pdec(v) for k, v in pct.items()})
    return f"contract {name} discounts {dict(h.contracts[name].pct)}"


@cmd("ADD_POLICY")
def _add_policy(h, pos, kw):
    i, st, en, si, opd, cp = need(kw, "id", "start", "end", "si", "opd_limit", "copay")
    h.policies[i] = Policy(i, pdate(st), pdate(en), pdec(si), pdec(opd), pdec(cp),
                           {x.upper() for x in kw.get("excl", "").split(",") if x},
                           pmap(kw.get("wait"), int), int(kw.get("initial_wait", 0)),
                           pdec(kw["room_cap"]) if "room_cap" in kw else None)
    return f"policy {i} SI {si} OPD {opd} copay {cp}%"


@cmd("ADD_ITEM")
def _add_item(h, pos, kw):
    code, name, typ, price = need(kw, "code", "name", "type", "price")
    typ = typ.upper()
    if typ not in ("PROCEDURE", "LAB", "PHARMACY", "IMPLANT", "COSMETIC", "ROOM"):
        raise OPDError("BAD_TYPE", typ)
    h.items[code] = Item(code, name, typ, pdec(price), pdec(kw.get("gst", "12")),
                         kw.get("dept", "").upper() or None, kw.get("daycare", "no").lower() in ("yes", "true", "1"))
    return f"item {code} {typ} {pdec(price)}"


@cmd("ADD_PACKAGE")
def _add_package(h, pos, kw):
    code, name, price, items = need(kw, "code", "name", "price", "items")
    its = [(c, int(q or 1)) for c, q in pmap(items).items()]
    for c, _ in its:
        if c not in h.items:
            raise OPDError("NO_ITEM", f"package item {c} not in catalogue")
    h.packages[code] = Package(code, name, pdec(price), its, kw.get("dept", "").upper() or None)
    return f"package {code} price {pdec(price)} items {items}"


# ------------------------------------------------------------------ scheduling commands
@cmd("SLOTS")
def _slots(h, pos, kw):
    did, d = need(kw, "doctor", "date")
    doc = h.doctor(did)
    sl = h.by_day.get((doc.id, pdate(d)), [])
    if not sl:
        return f"{doc.id} has no slots on {d}"
    return f"{doc.id} {d}: {len(sl)} slots\n" + "\n".join(
        f"      {fmt_slot(s)} {s.status}" + (f" {s.appt_id}" if s.appt_id else "") for s in sl)


@cmd("BOOK")
def _book(h, pos, kw):
    pid, did = need(kw, "patient", "doctor")
    p, doc = h.patient(pid), h.doctor(did)
    s = resolve_slot(h, kw, doc)
    a = sch.book(h, p, doc, s)
    extra = f", DEPOSIT Rs{a.deposit} collected" if a.deposit else ""
    return f"{a.id} {p.id} with {doc.id} {fmt_slot(s)} [{a.visit_type}]{extra}"


@cmd("RESCHEDULE")
def _resched(h, pos, kw):
    (aid,) = need(kw, "appt")
    a = h.appt(aid)
    s = resolve_slot(h, kw, h.doctor(a.doctor_id))
    new, fee, due = sch.reschedule(h, a, s)
    return f"{a.id} -> {new.id} {fmt_slot(s)}" + (f"; late-change fee Rs{fee} (Rs{due} due)" if fee else "")


@cmd("CANCEL")
def _cancel(h, pos, kw):
    (aid,) = need(kw, "appt")
    fee, refund, due = sch.cancel(h, h.appt(aid), kw.get("by", "PATIENT").upper())
    return f"{aid} cancelled" + (f"; fee Rs{fee}" if fee else "; no fee") + \
        (f"; deposit refund Rs{refund}" if refund else "") + (f"; Rs{due} due" if due else "")


@cmd("DOCTOR_CANCEL")
def _doc_cancel(h, pos, kw):
    did, d = need(kw, "doctor", "date")
    doc = h.doctor(did)
    msgs = sch.doctor_cancel_session(h, doc, pdate(d), int(kw["session"]) if "session" in kw else None)
    return f"{did} cancelled {d}: {len(msgs)} appointments" + "".join(f"\n      {m}" for m in msgs)


@cmd("ACCEPT_OFFER")
def _accept(h, pos, kw):
    oid, sid = need(kw, "offer", "slot")
    o = h.offers.get(oid)
    if not o or o.status != "OPEN":
        raise OPDError("NO_OFFER", f"offer {oid} not open")
    if sid not in o.slot_ids:
        raise OPDError("NOT_OFFERED", f"slot {sid} not in offer {oid}: {o.slot_ids}")
    old = h.appts[o.appt_id]
    a = sch.book(h, h.patients[o.patient_id], h.doctors[old.doctor_id], h.slots[sid], "OFFER")
    a.deposit = max(a.deposit, old.deposit)
    old.deposit_refund = D0
    o.status = "ACCEPTED"
    return f"{a.id} booked from offer {oid}: {fmt_slot(h.slots[sid])}"


@cmd("WALKIN")
def _walkin(h, pos, kw):
    pid, did = need(kw, "patient", "doctor")
    a = sch.walkin(h, h.patient(pid), h.doctor(did))
    return f"{a.id} walk-in {pid} -> {fmt_slot(h.slots[a.slot_id])} token T{a.token}"


@cmd("EMERGENCY")
def _emerg(h, pos, kw):
    pid, did = need(kw, "patient", "doctor")
    a = sch.emergency(h, h.patient(pid), h.doctor(did))
    return f"{a.id} EMERGENCY {pid} -> {did} token T{a.token}, priority 0"


@cmd("CHECKIN")
def _checkin(h, pos, kw):
    (aid,) = need(kw, "appt")
    a = sch.checkin(h, h.appt(aid))
    return f"{a.id} token T{a.token}" + (" LATE (>15m): slot priority lost" if a.late else "")


@cmd("NOSHOW")
def _noshow(h, pos, kw):
    (aid,) = need(kw, "appt")
    a = sch.noshow(h, h.appt(aid))
    p = h.patients[a.patient_id]
    n = sch.recent_noshows(h, p)
    return f"{a.id} marked NO-SHOW ({n} in last {h.cfg.noshow_window_days}d)" + \
        (f"; future bookings need Rs{h.cfg.deposit} deposit" if n >= h.cfg.noshow_limit else "") + \
        (f"; deposit Rs{a.deposit} forfeited" if a.deposit else "")


@cmd("CLOSE_DAY")
def _close(h, pos, kw):
    (d,) = need(kw, "date")
    return f"{sch.close_day(h, pdate(d))} remaining bookings marked no-show"


@cmd("QUEUE")
def _queue(h, pos, kw):
    did, = need(kw, "doctor")
    order = sch.queue_order(h, did, pdate(kw["date"]) if "date" in kw else h.now.date())
    if not order:
        return f"{did} queue empty"
    names = {0: "EMERGENCY", 1: "SENIOR70+", 2: "PRE-BOOKED", 3: "WALK-IN/LATE"}
    return f"{did} queue" + "".join(
        f"\n      #{i} {a.id} T{a.token} {a.patient_id} [{names[sch.tier(h, a)]}]" for i, a in enumerate(order, 1))


@cmd("NEXT")
def _next(h, pos, kw):
    (did,) = need(kw, "doctor")
    a = sch.next_patient(h, did)
    return f"{did} calls {a.id} ({a.patient_id}) T{a.token}"


@cmd("COMPLETE")
def _complete(h, pos, kw):
    (aid,) = need(kw, "appt")
    a = sch.complete(h, h.appt(aid))
    billing.recompute(h, billing.get_bill(h, a))
    return f"{a.id} consultation done ({a.visit_type})"


@cmd("DOCTOR_LATE")
def _late(h, pos, kw):
    did, d, m = need(kw, "doctor", "date", "minutes")
    msgs = sch.doctor_late(h, h.doctor(did), pdate(d), int(m))
    return msgs[0] + "".join(f"\n      {x}" for x in msgs[1:])


# ------------------------------------------------------------------ billing / insurance
@cmd("BILL_ADD")
def _bill_add(h, pos, kw):
    aid, item = need(kw, "appt", "item")
    b = billing.add_item(h, h.appt(aid), item, kw.get("qty", 1))
    return f"{aid} + {item} x{kw.get('qty', 1)}; running total {b.total}"


@cmd("BILL_PKG")
def _bill_pkg(h, pos, kw):
    aid, pk = need(kw, "appt", "package")
    b = billing.add_package(h, h.appt(aid), pk)
    return f"{aid} + package {pk}; running total {b.total}"


@cmd("BILL_SKIP")
def _bill_skip(h, pos, kw):
    aid, pk, item = need(kw, "appt", "package", "item")
    b = billing.skip_package_item(h, h.appt(aid), pk, item)
    return f"{aid} package {pk} item {item} not performed; running total {b.total}"


@cmd("PREAUTH")
def _preauth(h, pos, kw):
    (aid,) = need(kw, "appt")
    c = billing.preauth(h, h.appt(aid))
    why = ", ".join(sorted({r for _, r, _ in c.deductions})) or "none"
    return f"{c.id} pre-auth {c.status}: insurer approves Rs{c.preauth_amount} (co-pay Rs{c.copay}); deductions: {why}"


@cmd("BILL_FINAL")
def _bill_final(h, pos, kw):
    (aid,) = need(kw, "appt")
    a = h.appt(aid)
    b = billing.finalise(h, a)
    return billing.render(h, b)


@cmd("BILL_SHOW")
def _bill_show(h, pos, kw):
    (aid,) = need(kw, "appt")
    a = h.appt(aid)
    b = billing.get_bill(h, a)
    if b.status == "OPEN":
        billing.recompute(h, b)
    return billing.render(h, b)


@cmd("CLAIM")
def _claim(h, pos, kw):
    (aid,) = need(kw, "appt")
    c = billing.reimburse(h, h.appt(aid))
    why = ", ".join(sorted({r for _, r, _ in c.deductions})) or "none"
    return f"{c.id} reimbursement {c.status}: insurer pays Rs{c.amount}; deductions: {why}"


@cmd("REPORT")
def _report(h, pos, kw):
    (kind,) = need(kw, "kind")
    frm = pdate(kw["from"]) if "from" in kw else date(2000, 1, 1)
    to = pdate(kw["to"]) if "to" in kw else date(2100, 1, 1)
    k = kind.lower()
    if k == "utilisation":
        return reports.utilisation(h, frm, to)
    if k == "noshow":
        return reports.noshow_rate(h, frm, to)
    if k == "revenue":
        return reports.revenue(h, frm, to)
    if k == "claims":
        return reports.claims(h)
    raise OPDError("BAD_REPORT", "kind = utilisation | noshow | revenue | claims")


# ------------------------------------------------------------------ driver
def execute(h: Hospital, line: str) -> str:
    toks = shlex.split(line, comments=True)
    if not toks:
        return ""
    verb = toks[0].upper()
    pos = [t for t in toks[1:] if "=" not in t]
    kw = {k.lower(): v for k, _, v in (t.partition("=") for t in toks[1:] if "=" in t)}
    if verb not in HANDLERS:
        raise OPDError("UNKNOWN_COMMAND", verb)
    return HANDLERS[verb](h, pos, kw)


def run_lines(h: Hospital, lines, emit=print) -> dict:
    stats = {"ok": 0, "error": 0}
    for n, raw in enumerate(lines, 1):
        if not raw.strip() or raw.strip().startswith("#"):
            if raw.strip().startswith("##"):
                emit(f"\n{raw.strip()}")
            continue
        verb = raw.split()[0].upper()
        try:
            msg = execute(h, raw)
            stats["ok"] += 1
            emit(f"[{n:03}] {verb:<13} OK    {msg}")
        except OPDError as e:
            stats["error"] += 1
            emit(f"[{n:03}] {verb:<13} ERROR {e}")
        except ValueError as e:
            stats["error"] += 1
            emit(f"[{n:03}] {verb:<13} ERROR BAD_VALUE: {e}")
    return stats


def run_file(path, cfg: Config = Config(), emit=print):
    h = Hospital(cfg)
    with open(path, encoding="utf-8") as f:
        stats = run_lines(h, f.read().splitlines(), emit)
    return h, stats
