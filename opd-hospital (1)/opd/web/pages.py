"""HTML for every page. Pure functions: (App, query) -> body HTML. All dynamic text is escaped."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from html import escape as e

from .. import reports, scheduling as sch
from ..billing import claim_lines, get_bill, recompute
from .rules import RULES

NAV = [("/", "Dashboard"), ("/doctors", "Doctors"), ("/slots", "Slots"), ("/patients", "Patients"),
       ("/appointments", "Appointments"), ("/queue", "Queue"), ("/billing", "Billing"),
       ("/insurance", "Insurance"), ("/reports", "Reports"), ("/console", "Console"), ("/rules", "Rules")]
DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
TIER = {0: "EMERGENCY", 1: "SENIOR 70+", 2: "PRE-BOOKED", 3: "WALK-IN / LATE"}


# ------------------------------------------------------------------ small HTML helpers
def money(x):
    return f"{x:,.2f}"


def badge(s):
    return f'<span class="badge b-{e(s)}">{e(s)}</span>'


def opts(pairs, sel=None, blank=None):
    out = [f'<option value="">{e(blank)}</option>'] if blank is not None else []
    out += [f'<option value="{e(v)}"{" selected" if v == sel else ""}>{e(l)}</option>' for v, l in pairs]
    return "".join(out)


def fld(name, label, kind="text", value="", options=None, blank=None, req=False, ph=""):
    r = " required" if req else ""
    if kind == "select":
        ctl = f'<select name="{name}"{r}>{opts(options, value, blank)}</select>'
    else:
        ctl = f'<input type="{kind}" name="{name}" value="{e(value)}" placeholder="{e(ph)}"{r}>'
    return f"<div><label>{e(label)}</label>{ctl}</div>"


def form(verb, ret, fields, label="Submit", cls=""):
    return (f'<form method="post" action="/act"><input type="hidden" name="_verb" value="{verb}">'
            f'<input type="hidden" name="_ret" value="{e(ret)}"><div class="row">{fields}</div>'
            f'<button class="{cls}">{e(label)}</button></form>')


def mini(verb, ret, label, cls="sm", **kw):
    hid = "".join(f'<input type="hidden" name="{k}" value="{e(v)}">' for k, v in kw.items())
    return (f'<form class="inline" method="post" action="/act"><input type="hidden" name="_verb" value="{verb}">'
            f'<input type="hidden" name="_ret" value="{e(ret)}">{hid}<button class="{cls}">{e(label)}</button></form>')


def table(heads, rows, num=()):
    th = "".join(f'<th class="{"num" if i in num else ""}">{e(h)}</th>' for i, h in enumerate(heads))
    if not rows:
        return '<p class="muted">Nothing here yet.</p>'
    tr = "".join("<tr>" + "".join(f'<td class="{"num" if i in num else ""}">{c}</td>' for i, c in enumerate(r)) + "</tr>"
                 for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"


def card(title, body, cls=""):
    return f'<section class="card {cls}"><h2>{e(title)}</h2>{body}</section>'


def layout(app, title, active, body):
    nav = "".join(f'<a href="{u}" class="{"on" if u == active else ""}">{e(n)}</a>' for u, n in NAV)
    fl = "".join(f'<div class="flash {k}" role="status">{e(m)}</div>' for k, m in app.take_flash())
    now = app.h.now
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)} · Sip Hospital OPD</title>
<link rel="stylesheet" href="/static/style.css"></head><body>
<header class="top"><div class="in"><a class="brand" href="/">Sip Hospital<small>Out-Patient Department</small></a>
<div class="clock" title="Simulated hospital clock">🕘 {now:%a %d %b %Y, %H:%M}</div></div></header>
<nav class="menu"><div class="in">{nav}</div></nav>
<main><h1>{e(title)}</h1>{fl}{body}</main>
<footer>Sip Hospital OPD · every action runs through the rule-checked command engine (see Rules)</footer>
</body></html>"""


# ------------------------------------------------------------------ option lists
def doc_opts(h):
    return [(d.id, f"{d.id} · {d.name} · {d.dept}") for d in h.doctors.values()]


def pat_opts(h):
    return [(p.id, f"{p.id} · {p.name} ({p.category}, {p.age}y)") for p in h.patients.values()]


def appt_label(h, a):
    return f"{a.id} · {a.patient_id} · {a.doctor_id} · {a.date} · {a.status}"


# ------------------------------------------------------------------ pages
def dashboard(app, q):
    h = app.h
    today = h.now.date()
    ta = [a for a in h.appts.values() if a.date == today and a.status != "CANCELLED"]
    waiting = sum(a.status == "CHECKED_IN" for a in ta)
    done = sum(a.status == "DONE" for a in ta)
    rev = sum(x[3] for x in h.ledger if x[4] != "GST")
    stats = [("Doctors", len(h.doctors)), ("Patients", len(h.patients)), ("Appointments today", len(ta)),
             ("Waiting now", waiting), ("Seen today", done), ("Revenue (ex-GST)", "Rs " + money(rev))]
    st = "".join(f'<div class="card stat"><b>{v}</b><span>{e(k)}</span></div>' for k, v in stats)
    clock = (f'<form method="post" action="/clock"><div class="row">{fld("d", "Date", "date", f"{h.now:%Y-%m-%d}", req=True)}'
             f'{fld("t", "Time", "time", f"{h.now:%H:%M}", req=True)}</div>'
             '<button class="alt">Set clock</button> <button name="mode" value="sync">Sync to wall clock</button> '
             '<button name="mode" value="plus1h">+1 hour</button> <button name="mode" value="nextday">Next day 08:00</button></form>'
             '<p class="muted">The clock only moves forward. It drives booking windows (BR-05/06), cancellation fees (BR-13), '
             'late arrival (BR-11) and the rolling 30-day slot window (BR-02).</p>')
    rows = [[e(a.id), e(a.patient_id), e(a.doctor_id), (h.slots[a.slot_id].start.strftime("%H:%M") if a.slot_id else "—"),
             e(a.channel), e(a.visit_type), badge(a.status)] for a in sorted(
        ta, key=lambda a: (h.slots[a.slot_id].start if a.slot_id else h.now))]
    sched = table(["Appt", "Patient", "Doctor", "Slot", "Channel", "Visit", "Status"], rows)
    return (f'<div class="grid g4">{st}</div><div class="grid g2" style="margin-top:18px">'
            f'{card("Hospital clock", clock)}{card("Today’s schedule", sched)}</div>')


def doctors(app, q):
    h = app.h
    rows = []
    for d in h.doctors.values():
        groups = {}
        for s in d.sessions:
            groups.setdefault((s.start, s.end, s.slot_min, s.brk), []).append(DAYS[s.dow])
        ros = "<br>".join(f'{",".join(sorted(v, key=DAYS.index))} {k[0]:%H:%M}–{k[1]:%H:%M} · {k[2]} min'
                          + (f' · break {k[3][0]:%H:%M}–{k[3][1]:%H:%M}' if k[3] else "") for k, v in groups.items()) or "—"
        lv = ", ".join(str(x) for x in sorted(d.leaves)) or "—"
        rows.append([e(d.id), e(d.name), e(d.dept), money(d.fee), ros, e(lv)])
    days = "".join(f'<label style="display:inline-block;margin-right:10px"><input type="checkbox" name="days" value="{x}" '
                   f'style="width:auto"> {x}</label>' for x in DAYS)
    docs = doc_opts(h)
    today = f"{h.now:%Y-%m-%d}"
    f_doc = form("ADD_DOCTOR", "/doctors", fld("id", "Doctor ID", req=True, ph="D4") + fld("name", "Name", req=True)
                 + fld("dept", "Department", req=True, ph="NEUROLOGY") + fld("fee", "Fee (Rs)", "number", req=True), "Add doctor")
    f_ros = (f'<form method="post" action="/act"><input type="hidden" name="_verb" value="ROSTER"><input type="hidden" name="_ret" value="/doctors">'
             f'<div class="row">{fld("doctor", "Doctor", "select", options=docs, req=True)}{fld("start", "Start", "time", "09:00", req=True)}'
             f'{fld("end", "End", "time", "13:00", req=True)}{fld("slot", "Slot length", "select", "15", [("10", "10 min"), ("15", "15 min"), ("20", "20 min")], req=True)}'
             f'{fld("break", "Break (optional)", ph="11:00-11:15")}</div><label>Days</label>{days}<br>'
             '<button>Add roster session</button></form><p class="muted">BR-01: slot length must be 10/15/20; the last slot ends by roster end.</p>')
    f_leave = form("LEAVE", "/doctors", fld("doctor", "Doctor", "select", options=docs, req=True) + fld("from", "From", "date", today, req=True)
                   + fld("to", "To (optional)", "date"), "Record leave")
    f_dc = form("DOCTOR_CANCEL", "/doctors", fld("doctor", "Doctor", "select", options=docs, req=True) + fld("date", "Date", "date", today, req=True)
                + fld("session", "Session # (optional)", "number", ph="0"), "Cancel session(s)", "danger")
    f_late = form("DOCTOR_LATE", "/doctors", fld("doctor", "Doctor", "select", options=docs, req=True) + fld("date", "Date", "date", today, req=True)
                  + fld("minutes", "Minutes late", "number", "20", req=True), "Report running late", "alt")
    return (card("Doctors and rosters", table(["ID", "Name", "Department", "Fee", "Weekly roster", "Leave dates"], rows, num=(3,))) +
            '<div class="grid g2" style="margin-top:18px">' + card("Add doctor", f_doc) + card("Add roster session", f_ros)
            + card("Leave (BR-01, BR-14)", f_leave + '<p class="muted">Leave removes slots; booked patients get rebooking offers for the next 3 sessions.</p>')
            + card("Cancel a session (BR-14)", f_dc) + card("Doctor running late (BR-15)", f_late +
            '<p class="muted">20+ minutes shifts all remaining slots; slots crossing roster end move to OVERBOOK or are rebooked.</p>') + "</div>")


def slots(app, q):
    h = app.h
    if not h.doctors:
        return card("Slots", "<p>Add a doctor first.</p>")
    did = q.get("doctor", next(iter(h.doctors)))
    d = date.fromisoformat(q.get("date", f"{h.now:%Y-%m-%d}"))
    sl = h.by_day.get((did, d), [])
    nav = (f'<a class="btn sm" href="/slots?doctor={e(did)}&date={d - timedelta(days=1)}">◀ Prev</a> '
           f'<a class="btn sm" href="/slots?doctor={e(did)}&date={d + timedelta(days=1)}">Next ▶</a>')
    pick = (f'<form method="get" action="/slots"><div class="row">{fld("doctor", "Doctor", "select", did, doc_opts(h))}'
            f'{fld("date", "Date", "date", d.isoformat())}</div><button class="alt">Show slots</button> {nav}</form>')
    if not sl:
        why = "on leave" if d in h.doctors[did].leaves else "not rostered that day (or outside the 30-day window)"
        body = f'<p class="muted">No slots: doctor {why}.</p>'
    else:
        body = ""
        sessions = {}
        for s in sl:
            sessions.setdefault(s.session_key[2], []).append(s)
        for idx, lst in sessions.items():
            reg = sum(s.kind == "REGULAR" and s.status != "CLOSED" for s in lst)
            ob = sum(s.kind == "OVERBOOK" and s.status != "CLOSED" for s in lst)
            body += f'<h3>Session {idx + 1}: {lst[0].session_start:%H:%M}–{lst[0].session_end:%H:%M} · {reg} regular + {ob} overbook</h3><div class="slots">'
            for s in lst:
                inner = f'{s.start:%H:%M}–{s.end:%H:%M}<small>{s.kind}{" · " + s.appt_id if s.appt_id else ""}</small>'
                if s.status == "FREE":
                    body += f'<a class="slot FREE {s.kind}" href="/appointments?doctor={e(did)}&slot={s.id}" title="Book {s.id}">{inner}</a>'
                else:
                    body += f'<span class="slot {s.status} {s.kind}">{inner}</span>'
            body += "</div>"
        body += ('<p class="muted" style="margin-top:14px"><b>Legend:</b> outlined blue = free · solid blue = booked · dashed gold = OVERBOOK '
                 '(follow-ups and corporate only, BR-04) · struck grey = closed. Click a free slot to book it.</p>')
    return card("Choose doctor and date", pick) + '<div style="height:18px"></div>' + card(f"{did} · {d:%A %d %B %Y}", body)


def patients(app, q):
    h = app.h
    rows = [[e(p.id), e(p.name), p.age, e(p.category), e(p.policy_id or "—"), e(p.contract or "—"),
             sch.recent_noshows(h, p), ("Rs %s" % h.cfg.deposit) if sch.recent_noshows(h, p) >= h.cfg.noshow_limit else "—"]
            for p in h.patients.values()]
    cats = [(c, c.title()) for c in h.cfg.categories]
    f_p = form("ADD_PATIENT", "/patients", fld("id", "Patient ID", req=True, ph="P9") + fld("name", "Name", req=True)
               + fld("age", "Age", "number", req=True) + fld("category", "Category", "select", options=cats, req=True)
               + fld("policy", "Insurance policy", "select", options=[(p, p) for p in h.policies], blank="— none —")
               + fld("contract", "Corporate contract", "select", options=[(c, c) for c in h.contracts], blank="— none —"), "Register patient")
    f_c = form("ADD_CONTRACT", "/patients", fld("name", "Contract name", req=True) + fld("consult", "Consult %", "number")
               + fld("lab", "Lab %", "number") + fld("procedure", "Procedure %", "number"), "Add corporate contract")
    return (card("Patients", table(["ID", "Name", "Age", "Category", "Policy", "Contract", "No-shows (90d)", "Deposit needed"], rows, num=(2, 6))) +
            '<div class="grid g2" style="margin-top:18px">' + card("Register patient", f_p) +
            card("Corporate contracts (BR-18)", table(["Contract", "Discounts %"], [[e(c.name), e(str({k: str(v) for k, v in c.pct.items()}))] for c in h.contracts.values()])
                 + f_c) + "</div>")


def appointments(app, q):
    h = app.h
    today = h.now.date()
    docs, pats = doc_opts(h), pat_opts(h)
    f_book = form("BOOK", "/appointments",
                  fld("patient", "Patient", "select", options=pats, req=True) + fld("doctor", "Doctor", "select", q.get("doctor", ""), docs, req=True)
                  + fld("slot", "Slot ID (or use date+time)", value=q.get("slot", "")) + fld("date", "Date", "date")
                  + fld("time", "Time", "time") + fld("kind", "Kind", "select", options=[("REGULAR", "Regular"), ("OVERBOOK", "OVERBOOK")], blank="Auto"),
                  "Book online")
    f_w = form("WALKIN", "/appointments", fld("patient", "Patient", "select", options=pats, req=True) + fld("doctor", "Doctor", "select", options=docs, req=True),
               "Register walk-in")
    f_em = form("EMERGENCY", "/appointments", fld("patient", "Patient", "select", options=pats, req=True) + fld("doctor", "Doctor", "select", options=docs, req=True),
                "Register emergency", "danger")
    f_cd = form("CLOSE_DAY", "/appointments", fld("date", "Date", "date", today.isoformat(), req=True), "Close day (mark unattended as no-show)", "danger")
    rows = []
    for a in reversed(list(h.appts.values())):
        s = h.slots.get(a.slot_id) if a.slot_id else None
        when = f"{s.start:%d %b %H:%M} {s.kind}" if s else f"{a.date:%d %b} (no slot)"
        act = ""
        if a.status == "BOOKED":
            if a.date == today:
                act += mini("CHECKIN", "/appointments", "Check in", appt=a.id) + " "
            act += mini("CANCEL", "/appointments", "Cancel", "sm danger", appt=a.id) + " "
            act += mini("NOSHOW", "/appointments", "No-show", "sm danger", appt=a.id)
            act += (f'<form class="inline" method="post" action="/act"><input type="hidden" name="_verb" value="RESCHEDULE">'
                    f'<input type="hidden" name="_ret" value="/appointments"><input type="hidden" name="appt" value="{a.id}">'
                    f'<input name="slot" placeholder="new slot id" style="width:110px;padding:3px"> <button class="sm alt">Reschedule</button></form>')
        dep = f"Rs {a.deposit}" if a.deposit else "—"
        rows.append([e(a.id), e(a.patient_id), e(a.doctor_id), e(when), e(a.channel), e(a.visit_type), dep, badge(a.status), act])
    offers = [[e(o.id), e(o.appt_id), e(o.patient_id), badge(o.status),
               (form("ACCEPT_OFFER", "/appointments", f'<input type="hidden" name="offer" value="{o.id}">'
                     + fld("slot", "Slot", "select", options=[(s, f"{s} · {h.slots[s].start:%d %b %H:%M}") for s in o.slot_ids if s in h.slots], req=True), "Accept")
                if o.status == "OPEN" and o.slot_ids else "—")] for o in h.offers.values()]
    return ('<div class="grid g2">' + card("Book an appointment (BR-04 to BR-08)", f_book + '<p class="muted">Online: up to 30 days ahead; same-day closes 2 h before the session; '
            'OVERBOOK only for follow-ups and corporate; follow-up within 14 days at 50% fee.</p>')
            + card("Walk-in (BR-07)", f_w + '<p class="muted">Takes the next free regular slot, else OVERBOOK; checked in at once.</p>'
                   + '<h3>Emergency (BR-09)</h3>' + f_em + '<h3>End of day</h3>' + f_cd) + "</div>"
            + '<div style="height:18px"></div>' + card("All appointments", table(["Appt", "Patient", "Doctor", "When", "Channel", "Visit", "Deposit", "Status", "Actions"], rows))
            + '<div style="height:18px"></div>' + card("Rebooking offers (BR-14)", table(["Offer", "Appt", "Patient", "Status", "Accept"], offers)))


def queue(app, q):
    h = app.h
    today = h.now.date()
    out = ""
    for d in h.doctors.values():
        order = sch.queue_order(h, d.id, today)
        inc = [a for a in h.appts.values() if a.doctor_id == d.id and a.date == today and a.status == "IN_CONSULT"]
        booked = [a for a in h.appts.values() if a.doctor_id == d.id and a.date == today and a.status == "BOOKED"]
        if not (order or inc or booked) and not d.sessions:
            continue
        rows = [[f"#{i}", e(a.id), f"T{a.token}", e(a.patient_id), f'<span class="tier">{TIER[sch.tier(h, a)]}</span>',
                 (f"{h.slots[a.slot_id].start:%H:%M}" if a.slot_id else "—"), f"{a.checkin:%H:%M}", "late" if a.late else ""] for i, a in enumerate(order, 1)]
        body = ""
        if inc:
            body += "<p><b>In consultation:</b> " + " ".join(f'{e(a.id)} ({e(a.patient_id)}) ' + mini("COMPLETE", "/queue", "Complete", "sm alt", appt=a.id) for a in inc) + "</p>"
        body += table(["Pos", "Appt", "Token", "Patient", "Priority tier", "Slot", "Checked in", ""], rows)
        body += mini("NEXT", "/queue", "Call next patient", "alt", doctor=d.id) if order and not inc else ""
        if booked:
            body += "<h3>Booked, not yet arrived</h3>" + table(["Appt", "Patient", "Slot", ""], [
                [e(a.id), e(a.patient_id), f"{h.slots[a.slot_id].start:%H:%M}", mini("CHECKIN", "/queue", "Check in", appt=a.id) + " " + mini("NOSHOW", "/queue", "No-show", "sm danger", appt=a.id)]
                for a in booked if a.slot_id])
        body += form("DOCTOR_LATE", "/queue", f'<input type="hidden" name="doctor" value="{d.id}"><input type="hidden" name="date" value="{today}">'
                     + fld("minutes", "Doctor late by (min)", "number", "20"), "Report late (BR-15)")
        out += card(f"{d.name} · {d.dept} ({d.id})", body) + '<div style="height:18px"></div>'
    notes = "".join(f"<li>{e(n)}</li>" for n in h.notices[-8:]) or '<li class="muted">None</li>'
    return (out or card("Queue", "<p>No doctors yet.</p>")) + card("Patient notifications (running-late shifts)", f"<ul>{notes}</ul>") + \
        '<p class="muted">Order (BR-10): emergency → seniors 70+ → pre-booked in slot order → walk-ins. Arriving more than 15 min after slot start loses slot priority (BR-11).</p>'


def billing(app, q):
    h = app.h
    live = [a for a in h.appts.values() if a.status not in ("CANCELLED", "NOSHOW")]
    sel = q.get("appt", live[-1].id if live else "")
    pick = (f'<form method="get" action="/billing"><div class="row">{fld("appt", "Appointment", "select", sel, [(a.id, appt_label(h, a)) for a in live])}</div>'
            '<button class="alt">Open bill</button></form>')
    body = card("Select appointment", pick)
    if sel in h.appts and h.appts[sel] in live:
        a = h.appts[sel]
        bill = get_bill(h, a)
        if bill.status == "OPEN":
            recompute(h, bill)
        rows = [[e(l.code), e(l.desc), e(l.type), l.qty, money(l.gross), money(l.disc), money(l.gst), money(l.total)] for l in bill.lines]
        tot = (f'<p><b>Subtotal</b> {money(bill.subtotal)} · <b>Discount</b> {money(bill.discount)} · <b>GST</b> {money(bill.gst)} · '
               f'<b>TOTAL Rs {money(bill.total)}</b> {badge(bill.status)}</p>')
        if bill.status == "FINAL":
            tot += (f'<p>Insurer pays <b>{money(bill.insurer)}</b> · deposit adjusted <b>{money(bill.deposit_applied)}</b> · '
                    f'<b>Patient pays Rs {money(bill.patient_pay)}</b></p>')
        body += '<div style="height:18px"></div>' + card(f"Bill for {a.id} · {a.patient_id} · {a.visit_type}",
                                                       table(["Code", "Description", "Type", "Qty", "Gross", "Discount", "GST", "Total"], rows, num=(3, 4, 5, 6, 7)) + tot)
        ret = f"/billing?appt={a.id}"
        p = h.patients[a.patient_id]
        acts = ""
        if bill.status == "OPEN":
            acts += card("Add item (lab, pharmacy, procedure…)", form("BILL_ADD", ret, f'<input type="hidden" name="appt" value="{a.id}">'
                         + fld("item", "Item", "select", options=[(i.code, f"{i.code} · {i.name} · {i.type} · Rs {i.price}") for i in h.items.values()], req=True)
                         + fld("qty", "Qty", "number", "1"), "Add item"))
            acts += card("Package (BR-16/17)", form("BILL_PKG", ret, f'<input type="hidden" name="appt" value="{a.id}">'
                         + fld("package", "Package", "select", options=[(k.code, f"{k.code} · {k.name} · Rs {k.price}") for k in h.packages.values()], req=True), "Add package")
                         + "<h3>Mark package item as not performed</h3>"
                         + form("BILL_SKIP", ret, f'<input type="hidden" name="appt" value="{a.id}">'
                                + fld("package", "Package", "select", options=[(k.code, k.code) for k in h.packages.values()], req=True)
                                + fld("item", "Item", "select", options=[(i.code, i.code) for i in h.items.values()], req=True), "Refund at list price", "alt"))
            fin = ""
            if p.policy_id:
                fin += mini("PREAUTH", ret, "Request cashless pre-auth", "alt", appt=a.id) + " "
            fin += mini("BILL_FINAL", ret, "Finalise bill", "", appt=a.id)
            acts += card("Insurance and finalise", fin + '<p class="muted">Finalising needs the consultation to be DONE (complete it from the Queue page).</p>')
        elif p.policy_id and a.id not in h.claims:
            acts += card("Reimbursement", mini("CLAIM", ret, "File reimbursement claim", "alt", appt=a.id))
        c = h.claims.get(a.id)
        if c:
            acts += card(f"Claim {c.id}", f'<p>{e(c.kind)} · {badge(c.stage)} {badge(c.status)}</p><p>Pre-auth Rs {money(c.preauth_amount)} · insurer pays Rs {money(c.amount)} · co-pay Rs {money(c.copay)}</p>'
                         + table(["Line", "Reason", "Amount"], [[e(x), e(r), money(v)] for x, r, v in c.deductions]))
        body += '<div class="grid g2" style="margin-top:18px">' + acts + "</div>"
    items = table(["Code", "Name", "Type", "Price", "GST%", "Dept", "Day-care"], [[e(i.code), e(i.name), e(i.type), money(i.price), i.gst if i.type == "PHARMACY" else ("18" if i.type in ("IMPLANT", "COSMETIC") else "0"), e(i.dept or "—"), "yes" if i.daycare else ""] for i in h.items.values()], num=(3, 4))
    pk = table(["Code", "Name", "Price", "Items"], [[e(k.code), e(k.name), money(k.price), e(", ".join(f"{c}×{n}" for c, n in k.items))] for k in h.packages.values()], num=(2,))
    f_i = form("ADD_ITEM", "/billing", fld("code", "Code", req=True) + fld("name", "Name", req=True)
               + fld("type", "Type", "select", options=[(t, t) for t in ("LAB", "PHARMACY", "PROCEDURE", "IMPLANT", "COSMETIC", "ROOM")], req=True)
               + fld("price", "Price", "number", req=True) + fld("gst", "GST % (pharmacy)", "number", "12") + fld("daycare", "Day-care", "select", options=[("no", "No"), ("yes", "Yes")]), "Add item")
    f_k = form("ADD_PACKAGE", "/billing", fld("code", "Code", req=True) + fld("name", "Name", req=True) + fld("price", "Package price", "number", req=True)
               + fld("items", "Items", req=True, ph="LAB1:1,LAB2:1"), "Add package")
    return body + '<div class="grid g2" style="margin-top:18px">' + card("Item catalogue", items + f_i) + card("Packages", pk + f_k) + "</div>"


def insurance(app, q):
    h = app.h
    prow = [[e(p.id), f"{p.start} → {p.end}", money(p.sum_insured), money(p.used), money(p.hold), money(p.sum_insured - p.used - p.hold),
             money(p.opd_limit - p.opd_used), f"{p.copay_pct}%", e(", ".join(sorted(p.exclusions)) or "—"), e(str(p.waiting) if p.waiting else "—"), e(str(p.room_cap or "—"))] for p in h.policies.values()]
    crow = [[e(c.id), e(c.appt_id), e(c.policy_id), e(c.kind), badge(c.stage), badge(c.status), money(c.preauth_amount), money(c.amount), money(c.copay),
             e(", ".join(sorted({r for _, r, _ in c.deductions})) or "—")] for c in h.claims.values()]
    f = form("ADD_POLICY", "/insurance", fld("id", "Policy ID", req=True) + fld("start", "Start", "date", req=True) + fld("end", "End", "date", req=True)
             + fld("si", "Sum insured", "number", req=True) + fld("opd_limit", "OPD sub-limit", "number", req=True) + fld("copay", "Co-pay %", "number", "10", req=True)
             + fld("excl", "Exclusions", ph="COSMETIC,CS1") + fld("wait", "Waiting days", ph="PR2:90,LAB:30") + fld("initial_wait", "Initial wait (days)", "number", "0")
             + fld("room_cap", "Room-rent cap / day", "number"), "Add policy")
    return (card("Policies", table(["Policy", "Validity", "Sum insured", "Used", "On hold", "SI left", "OPD left", "Co-pay", "Exclusions", "Waiting", "Room cap"], prow, num=(2, 3, 4, 5, 6)))
            + '<div style="height:18px"></div>' + card("Claims (BR-22 to BR-25)", table(["Claim", "Appt", "Policy", "Kind", "Stage", "Status", "Pre-auth", "Insurer pays", "Co-pay", "Reasons"], crow, num=(6, 7, 8)))
            + '<div class="grid g2" style="margin-top:18px">' + card("Add policy", f) + card("Rejection / deduction reasons", f"<pre>{e(reports.claims(h))}</pre>") + "</div>")


def reports_page(app, q):
    h = app.h
    frm = date.fromisoformat(q["from"]) if q.get("from") else date(2000, 1, 1)
    to = date.fromisoformat(q["to"]) if q.get("to") else date(2100, 1, 1)
    f = (f'<form method="get" action="/reports"><div class="row">{fld("from", "From", "date", q.get("from", ""))}{fld("to", "To", "date", q.get("to", ""))}</div>'
         '<button class="alt">Apply range</button></form>')
    return (card("Range", f) + '<div class="grid g2" style="margin-top:18px">'
            + card("Utilisation", f"<pre>{e(reports.utilisation(h, frm, to))}</pre>") + card("No-show rate", f"<pre>{e(reports.noshow_rate(h, frm, to))}</pre>")
            + "</div><div style=\"height:18px\"></div>" + card("Revenue by department", f"<pre>{e(reports.revenue(h, frm, to))}</pre>")
            + '<div style="height:18px"></div>' + card("Claim rejection reasons", f"<pre>{e(reports.claims(h))}</pre>"))


def console(app, q, transcript=None, script=""):
    t = f"<pre>{e(transcript)}</pre>" if transcript else ""
    f = ('<form method="post" action="/console"><label>Command script (same format as the .cmd files; one command per line)</label>'
         f'<textarea name="script" spellcheck="false" placeholder="BOOK patient=P1 doctor=D1 date=... time=09:00">{e(script)}</textarea>'
         '<button class="alt">Run commands</button> <a class="btn" href="/journal">Download journal</a></form>')
    from ..engine import HANDLERS
    return card("Command console", f + t) + '<div style="height:18px"></div>' + card("Available commands", "<p>" + " · ".join(f"<code>{v}</code>" for v in sorted(HANDLERS)) + "</p>")


def rules(app, q):
    rows = [[f"<b>{e(i)}</b>", e(t), f'<code>{e(w)}</code>'] for i, t, w in RULES]
    flt = ('<input id="f" placeholder="Filter rules… (e.g. overbook, GST, BR-12)" aria-label="Filter rules">'
           '<script>document.getElementById("f").addEventListener("input",function(){var v=this.value.toLowerCase();'
           'document.querySelectorAll("#r tbody tr").forEach(function(r){r.style.display=r.textContent.toLowerCase().includes(v)?"":"none"})})</script>')
    return card("Business-rule register", flt + '<div id="r">' + table(["ID", "Rule", "Enforced in"], rows) + "</div>")


PAGES = {"/": dashboard, "/doctors": doctors, "/slots": slots, "/patients": patients, "/appointments": appointments,
         "/queue": queue, "/billing": billing, "/insurance": insurance, "/reports": reports_page, "/rules": rules}
TITLES = {"/": "Dashboard", "/doctors": "Doctors and Rosters", "/slots": "Slot Calendar", "/patients": "Patients",
          "/appointments": "Appointments", "/queue": "Day-of Queue", "/billing": "Billing and Catalogue",
          "/insurance": "Insurance and Claims", "/reports": "Reports", "/console": "Command Console", "/rules": "Business Rules"}
