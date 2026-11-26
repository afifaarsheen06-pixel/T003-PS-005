# Hospital OPD Back-end: Design Document

Command-file driven, no UI, pure Python 3 (standard library only).

```
python run.py sample/demo.cmd            # run a command file
python -m unittest discover -s tests -t .  # 28 tests
```

## 1. Architecture

| Module | Responsibility |
|---|---|
| `opd/core.py` | Domain dataclasses, `Config` (every tunable number), `Hospital` state, `OPDError`, `money()` (Decimal, half-up) |
| `opd/scheduling.py` | Slot generation, booking, reschedule, cancel, walk-in, emergency, queue, no-show, doctor late/leave |
| `opd/billing.py` | Bill lines, discounts, GST, packages, refunds, pre-auth, settlement, reimbursement |
| `opd/insurance.py` | Pure claim adjudication function (no state mutation) |
| `opd/reports.py` | Utilisation, no-show rate, revenue by department, claim rejection reasons |
| `opd/engine.py` | Command parser and dispatcher; one command per line, `VERB key=value` |

Design choices:
- **Time is explicit.** `CLOCK <date> <HH:MM>` sets "now"; it cannot go backwards and it rolls the 30-day slot window. Runs are fully deterministic and replayable.
- **Money is `Decimal`**, rounded half-up to paise per line, so totals equal the sum of printed lines.
- **Errors are values.** Rule violations raise `OPDError(code, msg, BR-id)`; the engine prints `ERROR CODE: message [BR-xx]` and carries on, so one bad line never corrupts state.
- **Slot ids are stable.** Roster regeneration reuses existing FREE slots and never deletes a booked one, so rebooking offers stay valid.

## 2. Command reference

| Area | Commands |
|---|---|
| Setup | `CLOCK`, `ADD_DOCTOR`, `ROSTER`, `LEAVE`, `ADD_PATIENT`, `ADD_CONTRACT`, `ADD_POLICY`, `ADD_ITEM`, `ADD_PACKAGE` |
| Scheduling | `SLOTS`, `BOOK`, `RESCHEDULE`, `CANCEL`, `DOCTOR_CANCEL`, `ACCEPT_OFFER`, `WALKIN`, `EMERGENCY` |
| Day-of | `CHECKIN`, `NOSHOW`, `CLOSE_DAY`, `QUEUE`, `NEXT`, `COMPLETE`, `DOCTOR_LATE` |
| Billing / insurance | `BILL_ADD`, `BILL_PKG`, `BILL_SKIP`, `BILL_SHOW`, `PREAUTH`, `BILL_FINAL`, `CLAIM` |
| Reports | `REPORT kind=utilisation\|noshow\|revenue\|claims [from= to=]` |

`BOOK` takes `slot=S12` or `date= time= [kind=OVERBOOK]`.

## 3. Business-rule register

| ID | Rule | Where |
|---|---|---|
| BR-01 | Slots = roster minus break minus leave. Slot length is 10/15/20 min per doctor. The last slot must end on or before roster end. | `gen_day`, `ROSTER` |
| BR-02 | Slots exist for today through today+30 (31 days) and roll forward as the clock advances. | `ensure_window`, `CLOCK` |
| BR-03 | Overbook capacity is floor(20% of regular slots) per session, marked `OVERBOOK`, co-timed with regular slots and spread evenly through the session. | `gen_day` |
| BR-04 | `OVERBOOK` slots are only for follow-ups and corporate patients (walk-ins may also take them, per BR-07). | `book` |
| BR-05 | Online booking is at most 30 days ahead and never in the past. | `book` |
| BR-06 | Same-day online booking closes 2 h before session start. | `book` |
| BR-07 | A walk-in takes the next free regular slot, otherwise an `OVERBOOK` slot, and is checked in immediately. No window rules apply. | `walkin` |
| BR-08 | Follow-up: within 14 days of a completed new consultation with the same doctor, billed at 50% of the fee, and may use `OVERBOOK`. Day 15 or later is a new consultation. | `classify` |
| BR-09 | Emergency: no slot, priority 0, full fee, straight into the queue. | `emergency` |
| BR-10 | Queue order: emergency, then seniors aged 70+, then pre-booked in slot order, then walk-ins (by check-in time). | `tier`, `queue_order` |
| BR-11 | Arriving more than 15 min after slot start loses slot priority and drops to the walk-in tier. Seniors 70+ keep their tier. | `checkin` |
| BR-12 | Three no-shows in 90 days means a Rs 200 deposit on future bookings. A deposit held on a no-show is forfeited. | `book`, `noshow` |
| BR-13 | Cancellation is free up to 4 h before the slot, otherwise a fee applies (any deposit is applied first). No fee if the doctor cancels. | `cancel` |
| BR-14 | Doctor cancellation or leave: no fee, deposit refunded, and each patient is offered one slot in each of the doctor's next 3 sessions. | `doctor_cancel_session`, `make_offers` |
| BR-15 | Doctor running late by 20 min or more shifts all remaining slots. Slots crossing roster end are closed if free. If booked, the patient moves to a spare `OVERBOOK` slot in that session, else is cancelled with offers (BR-14). Under 20 min is noted only. | `doctor_late` |
| BR-16 | Package price replaces item prices. It is apportioned across items by list price. | `recompute` |
| BR-17 | A package item not performed is refunded at list price, capped at the package price in total. | `recompute` |
| BR-18 | Category discounts: SENIOR 10% on consultation; STAFF 50% on consultation and 20% on lab; CORPORATE per contract. | `disc_rate` |
| BR-19 | No discount on pharmacy or on package items, ever. | `_mk` |
| BR-20 | GST: consultation, lab, procedure and day-care room are exempt. Pharmacy uses the item slab. Implants and cosmetic are 18%. | `gst_rate` |
| BR-21 | Follow-up 50% applies first, then the category discount on the reduced fee (multiplicative). | `recompute` |
| BR-22 | Claim: exclusions removed first. Covered = min(eligible bill, remaining sum insured, remaining OPD sub-limit). Co-pay is deducted from that. | `adjudicate` |
| BR-23 | Room-rent cap: if the daily rate exceeds the cap, the room line and all day-care lines are reduced by cap/rate. | `adjudicate` |
| BR-24 | Cashless: pre-auth adjudicates the estimate and holds the approved amount against the policy. Settlement is capped at the pre-auth, with any excess going to the patient. Without pre-auth the patient pays and files `CLAIM` (reimbursement). | `preauth`, `finalise`, `reimburse` |
| BR-25 | Policy validity, initial waiting period and per-code or per-type waiting periods reject lines (`POLICY_INACTIVE`, `WAITING_PERIOD…`). | `adjudicate` |
| BR-26 | A deposit is credited against the patient's share on the bill. Any excess is refunded. | `finalise` |
| BR-27 | Reschedule books the new slot first, so a failure changes nothing, then releases the old slot under BR-13. | `reschedule` |
| BR-28 | Report definitions (see below). | `reports.py` |

### Report definitions (BR-28)
- **Utilisation** = non-cancelled slot-bound appointments ÷ regular (non-closed) slots. `OVERBOOK` use can push it above 100%. "Attended" counts DONE, IN_CONSULT and CHECKED_IN.
- **No-show rate** = NOSHOW ÷ (DONE + IN_CONSULT + NOSHOW) among slot-bound appointments.
- **Revenue by department** = ledger of taxable amounts (excluding GST) by department and line type, including cancellation fees, forfeited deposits and package refunds. GST is a separate column.
- **Claim rejection reasons** = number of claims affected and total amount per reason: `EXCLUDED`, `WAITING_PERIOD`, `POLICY_INACTIVE`, `ROOM_RENT_CAP`, `SUM_INSURED_EXHAUSTED`, `OPD_SUBLIMIT`, `PREAUTH_CAP`.

## 4. Assumptions where the spec was silent

1. Cancellation fee is 25% of the consultation fee (`Config.cancel_fee_pct`).
2. A forfeited no-show deposit is recognised as revenue.
3. Co-pay is applied to min(eligible, SI, OPD sub-limit). Used SI, OPD sub-limit and pre-auth holds are tracked per policy.
4. "Seniors 70+" for queue priority is age-based, independent of the SENIOR billing category.
5. Procedures and day-care room are treated as exempt healthcare services; they are not in the "diagnostics" list but are not listed as taxable either.
6. A late pre-booked arrival is measured against the current (possibly shifted) slot start, so a doctor's delay never penalises the patient.
7. Package refund is literal list price (BR-17); this can leave one line net negative when the package discount is large.

## 5. Known limits

- State is in memory per run; the command file is the persistence format.
- One roster session per time range per day. Roster edits keep existing bookings.
- No concurrency model: commands execute sequentially.

## 6. Web application

`opd/web/` adds a themed multi-page front end (royal blue and gold) over the same engine. Forms post engine commands
through `POST /act`; the engine enforces every rule, and successful commands are journaled to `data/journal.cmd`
and replayed at start-up. See `docs/Code_Guide.pdf` for a page-by-page code explanation.
