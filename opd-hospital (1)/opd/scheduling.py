"""Slot generation, booking, cancellation, walk-ins, emergencies, queue, running-late."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .core import (Appointment, Hospital, Offer, OPDError, Slot, D0, money)

ACTIVE = ("BOOKED", "CHECKED_IN", "IN_CONSULT")


# --------------------------------------------------------------------------- slots
def window_dates(h: Hospital):
    today = h.now.date()
    return [today + timedelta(days=i) for i in range(h.cfg.window_days + 1)]   # BR-02


def gen_day(h: Hospital, doc, d: date, force: bool = False) -> None:
    """BR-01/BR-03: roster minus breaks minus leave; overbook slots spread evenly."""
    key = (doc.id, d)
    if key in h.by_day and not force:
        return
    old = h.by_day.get(key, [])
    kept = [s for s in old if s.status == "BOOKED"]          # never destroy a booking
    reusable = {(s.start, s.kind): s for s in old if s.status == "FREE"}   # keep ids stable (offers refer to them)
    taken = {(s.start, s.kind) for s in kept}
    new = []
    if d not in doc.leaves:
        todays = [s for s in doc.sessions if s.dow == d.weekday()]
        for idx, ses in enumerate(sorted(todays, key=lambda s: s.start)):
            start, end = datetime.combine(d, ses.start), datetime.combine(d, ses.end)
            step = timedelta(minutes=ses.slot_min)
            bs = be = None
            if ses.brk:
                bs, be = datetime.combine(d, ses.brk[0]), datetime.combine(d, ses.brk[1])
            t, reg = start, []
            while t + step <= end:                            # last slot must end <= roster end
                if bs and t < be and t + step > bs:           # overlaps break -> resume after it
                    t = be
                    continue
                reg.append((t, t + step))
                t += step
            key_s = (doc.id, d, idx)
            mk = lambda a, b, kind: Slot(h.nid("S"), doc.id, a, b, kind, key_s, start, end)
            slots = [(a, b, "REGULAR") for a, b in reg]
            n_ob = len(reg) * h.cfg.overbook_pct // 100       # floor(20%)
            for i in range(n_ob):
                a, b = reg[((i + 1) * len(reg)) // n_ob - 1]
                slots.append((a, b, "OVERBOOK"))
            for a, b, kind in slots:
                if (a, kind) in taken:
                    continue
                if (a, kind) in reusable and reusable[(a, kind)].session_key == key_s:
                    new.append(reusable.pop((a, kind)))
                    continue
                s = mk(a, b, kind)
                h.slots[s.id] = s
                new.append(s)
    for s in old:
        if s.status != "BOOKED" and s not in new:
            h.slots.pop(s.id, None)
    h.by_day[key] = sorted(kept + new, key=lambda s: (s.start, s.kind == "OVERBOOK"))


def ensure_window(h: Hospital) -> None:
    for doc in h.doctors.values():
        for d in window_dates(h):
            gen_day(h, doc, d)


def regen_doctor(h: Hospital, doc) -> None:
    for d in window_dates(h):
        gen_day(h, doc, d, force=True)


# --------------------------------------------------------------------------- helpers
def classify(h: Hospital, p, doc, d: date) -> str:
    """BR-08: follow-up if a completed NEW consult with this doctor is <=14 days old."""
    anchors = [a.date for a in h.appts.values()
               if a.patient_id == p.id and a.doctor_id == doc.id
               and a.status == "DONE" and a.visit_type == "NEW"]
    if anchors and 0 <= (d - max(anchors)).days <= h.cfg.followup_days:
        return "FOLLOWUP"
    return "NEW"


def recent_noshows(h: Hospital, p) -> int:
    cut = h.now.date() - timedelta(days=h.cfg.noshow_window_days)
    return sum(1 for x in p.noshows if x > cut)


def consult_fee(h: Hospital, a: Appointment):
    doc = h.doctors[a.doctor_id]
    if a.visit_type == "FOLLOWUP":
        return money(doc.fee * h.cfg.followup_pct / 100)
    return doc.fee


def _ob_ok(p, visit, channel) -> bool:
    return visit == "FOLLOWUP" or p.category == "CORPORATE" or channel == "WALKIN"   # BR-04


def _new_appt(h, p, doc, slot, channel, visit, deposit):
    a = Appointment(h.nid("A"), p.id, doc.id, (slot.start.date() if slot else h.now.date()),
                    slot.id if slot else None, channel, visit, deposit=deposit)
    h.appts[a.id] = a
    if slot:
        slot.status, slot.appt_id = "BOOKED", a.id
    return a


# --------------------------------------------------------------------------- booking
def book(h: Hospital, p, doc, slot: Slot, channel: str = "ONLINE", ignore: str = None) -> Appointment:
    if slot.doctor_id != doc.id:
        raise OPDError("SLOT_MISMATCH", f"slot {slot.id} belongs to {slot.doctor_id}")
    if slot.status != "FREE":
        raise OPDError("SLOT_TAKEN", f"slot {slot.id} is {slot.status}")
    d, now = slot.start.date(), h.now
    if channel != "WALKIN" and slot.start <= now:
        raise OPDError("PAST_SLOT", "slot already started", "BR-05")
    if channel == "ONLINE":
        if (d - now.date()).days > h.cfg.window_days:
            raise OPDError("WINDOW", f"online booking only {h.cfg.window_days} days ahead", "BR-05")
        if d == now.date() and now > slot.session_start - timedelta(hours=h.cfg.same_day_close_h):
            raise OPDError("SAME_DAY_CLOSED",
                           f"same-day booking closed {h.cfg.same_day_close_h}h before session", "BR-06")
    for a in h.appts.values():
        if (a.patient_id == p.id and a.doctor_id == doc.id and a.date == d
                and a.status in ACTIVE and a.id != ignore):
            raise OPDError("DUPLICATE", f"{p.id} already has {a.id} with {doc.id} on {d}")
    visit = classify(h, p, doc, d)
    if slot.kind == "OVERBOOK" and not _ob_ok(p, visit, channel):
        raise OPDError("OVERBOOK_NOT_ALLOWED", "OVERBOOK only for follow-ups and corporate", "BR-04")
    deposit = h.cfg.deposit if recent_noshows(h, p) >= h.cfg.noshow_limit else D0   # BR-12
    return _new_appt(h, p, doc, slot, channel, visit, deposit)


def _release(slot: Slot):
    slot.status, slot.appt_id = "FREE", None


def cancel(h: Hospital, a: Appointment, by: str = "PATIENT"):
    """BR-13. Returns (fee, deposit_refund, fee_still_due)."""
    if a.status != "BOOKED":
        raise OPDError("NOT_CANCELLABLE", f"{a.id} is {a.status}")
    slot, doc = h.slots[a.slot_id], h.doctors[a.doctor_id]
    free = by == "DOCTOR" or slot.start - h.now >= timedelta(hours=h.cfg.free_cancel_h)
    fee = D0 if free else money(consult_fee(h, a) * h.cfg.cancel_fee_pct / 100)
    applied = min(a.deposit, fee)
    refund, due = a.deposit - applied, fee - applied
    a.status, a.cancelled_by, a.cancel_fee, a.deposit_refund = "CANCELLED", by, fee, refund
    _release(slot)
    if fee:
        h.ledger.append((h.now.date(), doc.dept, "CANCEL_FEE", fee, "CANCEL_FEE"))
    return fee, refund, due


def reschedule(h: Hospital, a: Appointment, new_slot: Slot):
    """BR-27: book new first (so failure changes nothing), then release old under cancel rules."""
    p, doc = h.patient(a.patient_id), h.doctor(a.doctor_id)
    if a.status != "BOOKED":
        raise OPDError("NOT_RESCHEDULABLE", f"{a.id} is {a.status}")
    new = book(h, p, doc, new_slot, "ONLINE", ignore=a.id)
    fee, refund, due = cancel(h, a, "PATIENT")
    if refund > new.deposit:
        new.deposit = refund          # deposit travels with the patient
    return new, fee, due


# --------------------------------------------------------------------------- doctor-side events
def make_offers(h: Hospital, a: Appointment, slot: Slot):
    """BR-14: one open slot in each of the doctor's next 3 sessions."""
    p = h.patients[a.patient_id]
    sessions = {}
    for (did, d), sl in h.by_day.items():
        if did != a.doctor_id:
            continue
        for s in sl:
            if s.status == "FREE" and s.start > h.now and s.session_start > slot.session_start:
                if s.kind == "REGULAR" or _ob_ok(p, "FOLLOWUP" if a.visit_type == "FOLLOWUP" else "NEW", "OFFER"):
                    sessions.setdefault(s.session_key, []).append(s)
    picks = []
    for key in sorted(sessions, key=lambda k: sessions[k][0].session_start)[: h.cfg.offers]:
        picks.append(min(sessions[key], key=lambda s: (s.kind == "OVERBOOK", s.start)).id)
    o = Offer(h.nid("O"), a.id, p.id, picks)
    h.offers[o.id] = o
    return o


def doctor_cancel_session(h: Hospital, doc, d: date, idx=None):
    """BR-14: no fee, deposit refunded, offers raised. Returns list of messages."""
    msgs = []
    for s in list(h.by_day.get((doc.id, d), [])):
        if idx is not None and s.session_key[2] != idx:
            continue
        if s.status == "BOOKED":
            a = h.appts[s.appt_id]
            if a.status not in ("BOOKED", "CHECKED_IN"):
                continue
            a.status, a.cancelled_by, a.deposit_refund = "CANCELLED", "DOCTOR", a.deposit
            o = make_offers(h, a, s)
            msgs.append(f"{a.id}({a.patient_id}) cancelled -> offer {o.id} slots {','.join(o.slot_ids) or 'none'}")
        s.status = "CLOSED"
    return msgs


def doctor_late(h: Hospital, doc, d: date, minutes: int):
    """BR-15: >=20 min late shifts slots; slots crossing roster end -> OVERBOOK or reschedule."""
    if minutes < h.cfg.late_shift_min:
        msg = f"{doc.id} late {minutes}m (<{h.cfg.late_shift_min}m): noted, no shift"
        h.notices.append(msg)
        return [msg]
    delta, msgs = timedelta(minutes=minutes), []
    movable = []
    for s in h.by_day.get((doc.id, d), []):
        if s.status == "CLOSED" or s.session_end <= h.now:
            continue
        if s.status == "BOOKED" and h.appts[s.appt_id].status in ("DONE", "IN_CONSULT", "NOSHOW"):
            continue
        movable.append(s)
    for s in movable:
        s.start += delta
        s.end += delta
    crossing = [s for s in movable if s.end > s.session_end]
    for s in crossing:
        if s.status == "FREE":
            s.status = "CLOSED"
            continue
        a = h.appts[s.appt_id]
        spare = sorted((x for x in movable if x.status == "FREE" and x.kind == "OVERBOOK"
                        and x.session_key == s.session_key and x.end <= x.session_end),
                       key=lambda x: x.start)
        if spare:
            t = spare[0]
            t.status, t.appt_id, a.slot_id = "BOOKED", a.id, t.id
            s.status, s.appt_id = "CLOSED", None
            msgs.append(f"{a.id} moved to OVERBOOK {t.id} at {t.start:%H:%M}")
        else:
            a.status, a.cancelled_by, a.deposit_refund = "CANCELLED", "DOCTOR", a.deposit
            s.status, s.appt_id = "CLOSED", None
            o = make_offers(h, a, s)
            msgs.append(f"{a.id} past roster end -> offer {o.id} slots {','.join(o.slot_ids) or 'none'}")
    for s in movable:
        if s.status == "BOOKED":
            a = h.appts[s.appt_id]
            h.notices.append(f"notify {a.patient_id}: {a.id} now {s.start:%H:%M}")
    msgs.insert(0, f"{doc.id} late {minutes}m: {len(movable)} slots shifted, {len(crossing)} crossed roster end")
    return msgs


# --------------------------------------------------------------------------- walk-in / emergency
def walkin(h: Hospital, p, doc) -> Appointment:
    """BR-07: next free regular slot, else OVERBOOK; checked in immediately."""
    if h.now.date() in doc.leaves:
        raise OPDError("ON_LEAVE", f"{doc.id} on leave today")
    today = [s for s in h.by_day.get((doc.id, h.now.date()), [])
             if s.status == "FREE" and s.end > h.now]
    pool = [s for s in today if s.kind == "REGULAR"] or [s for s in today if s.kind == "OVERBOOK"]
    if not pool:
        raise OPDError("NO_CAPACITY", f"no free or OVERBOOK slot left for {doc.id} today", "BR-07")
    a = book(h, p, doc, min(pool, key=lambda s: s.start), "WALKIN")
    checkin(h, a)
    return a


def emergency(h: Hospital, p, doc) -> Appointment:
    """BR-09: no slot, priority 0, full fee, straight to queue."""
    if h.now.date() in doc.leaves:
        raise OPDError("ON_LEAVE", f"{doc.id} on leave today")
    a = _new_appt(h, p, doc, None, "EMERGENCY", "NEW", D0)
    checkin(h, a)
    return a


# --------------------------------------------------------------------------- day-of queue
def checkin(h: Hospital, a: Appointment) -> Appointment:
    if a.status != "BOOKED" and not (a.channel in ("EMERGENCY", "WALKIN") and a.status == "BOOKED"):
        raise OPDError("BAD_STATE", f"{a.id} is {a.status}")
    if a.date != h.now.date():
        raise OPDError("NOT_TODAY", f"{a.id} is for {a.date}")
    a.status, a.checkin = "CHECKED_IN", h.now
    if a.slot_id and a.channel in ("ONLINE", "OFFER"):
        slot = h.slots[a.slot_id]
        a.late = h.now > slot.start + timedelta(minutes=h.cfg.late_grace_min)    # BR-11
    h.tokens[(a.doctor_id, a.date)] += 1
    a.token = h.tokens[(a.doctor_id, a.date)]
    return a


def tier(h: Hospital, a: Appointment) -> int:
    """BR-10: 0 emergency, 1 seniors 70+, 2 pre-booked on time, 3 walk-ins and late arrivals."""
    if a.channel == "EMERGENCY":
        return 0
    if h.patients[a.patient_id].age >= h.cfg.senior_priority_age:
        return 1
    if a.channel in ("ONLINE", "OFFER") and not a.late:
        return 2
    return 3


def queue_order(h: Hospital, did: str, d: date):
    waiting = [a for a in h.appts.values()
               if a.doctor_id == did and a.date == d and a.status == "CHECKED_IN"]

    def key(a):
        t = tier(h, a)
        if t == 2:
            s = h.slots[a.slot_id]
            return (t, s.start, s.kind == "OVERBOOK", a.token)
        return (t, a.checkin, a.token)
    return sorted(waiting, key=key)


def next_patient(h: Hospital, did: str) -> Appointment:
    order = queue_order(h, did, h.now.date())
    if not order:
        raise OPDError("QUEUE_EMPTY", f"nobody waiting for {did}")
    a = order[0]
    a.status = "IN_CONSULT"
    return a


def complete(h: Hospital, a: Appointment) -> Appointment:
    if a.status != "IN_CONSULT":
        raise OPDError("BAD_STATE", f"{a.id} is {a.status}, expected IN_CONSULT")
    a.status = "DONE"
    return a


def noshow(h: Hospital, a: Appointment) -> Appointment:
    """BR-12: record no-show; any deposit held is forfeited (assumption)."""
    if a.status != "BOOKED":
        raise OPDError("BAD_STATE", f"{a.id} is {a.status}")
    if a.slot_id and h.now < h.slots[a.slot_id].start:
        raise OPDError("TOO_EARLY", "slot has not started yet")
    a.status = "NOSHOW"
    h.patients[a.patient_id].noshows.append(a.date)
    if a.deposit:
        h.ledger.append((h.now.date(), h.doctors[a.doctor_id].dept, "NOSHOW_FORFEIT", a.deposit, "NOSHOW_FORFEIT"))
    return a


def close_day(h: Hospital, d: date):
    n = 0
    for a in list(h.appts.values()):
        if a.date == d and a.status == "BOOKED":
            noshow_t = h.now
            h.now = max(h.now, h.slots[a.slot_id].start)     # day closed: slot is in the past
            noshow(h, a)
            h.now = noshow_t
            n += 1
    return n
