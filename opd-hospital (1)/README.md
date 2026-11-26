# Sip Hospital OPD

Multi-speciality out-patient department system: doctor rosters and slot generation, booking with priority and
overbooking rules, day-of queue, billing (packages, discounts, GST), pharmacy and lab charges, insurance
claim adjudication, reports. Python 3.9+, **no dependencies**.

Two front ends over one rule-checked engine:

* **Web app** in a royal blue and gold theme, 11 pages (Dashboard, Doctors, Slots, Patients, Appointments, Queue, Billing, Insurance, Reports, Console, Rules).
* **Command files** (`.cmd`) for scripting and automated runs.

Every web form posts a real engine command, so the 28 business rules (BR-01…BR-28) apply identically in both.

## Run the web app

```bash
python -m opd.web                       # http://127.0.0.1:8000  (state saved to data/journal.cmd)
python -m opd.web --host 0.0.0.0 --port 8080

pip install . && opd-web                # as an installed command

docker build -t sip-opd .
docker run -p 8000:8000 -v opd-data:/data sip-opd
```

First start seeds three doctors, five patients, a policy, a price list and a package. Delete `data/journal.cmd` to reset.
Environment: `HOST`, `PORT`, `OPD_JOURNAL` (empty = in-memory), `OPD_START` (start date of a fresh journal).

> No login is built in. Run it on a trusted network or behind a reverse proxy that adds authentication.

## Run command files

```bash
python run.py sample/demo.cmd [--strict]
docker run --rm --entrypoint opd-run sip-opd sample/demo.cmd
```

## Test

```bash
python -m unittest discover -s tests -t .      # 37 tests (engine rules + HTTP tests of every page)
```

## Documentation

* `docs/Code_Guide.pdf`: explains the code behind every web page (rebuild with `python docs/build_code_guide.py`; needs `reportlab`).
* `DESIGN.md`: architecture, command reference, business-rule register BR-01…BR-28, assumptions.
