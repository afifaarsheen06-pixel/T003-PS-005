"""Builds docs/Code_Guide.pdf: explains the code behind every web page.
Code listings are extracted from the real source files, so they never drift from the app.
Run:  python docs/build_code_guide.py
"""
import inspect, re, sys, textwrap
from pathlib import Path
from xml.sax.saxutils import escape as xe

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from opd.web import pages  # noqa: E402

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, PageBreak, PageTemplate, Paragraph, Preformatted, Spacer,
                                Table, TableStyle, KeepTogether, NextPageTemplate, CondPageBreak)
from reportlab.platypus.tableofcontents import TableOfContents

FD = "/usr/share/fonts/truetype/dejavu/"
for n, f in (("Sans", "DejaVuSans.ttf"), ("Sans-B", "DejaVuSans-Bold.ttf"), ("Serif-B", "DejaVuSerif-Bold.ttf"),
             ("Mono", "DejaVuSansMono.ttf"), ("Sans-I", "DejaVuSans-Oblique.ttf")):
    pdfmetrics.registerFont(TTFont(n, FD + f))
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-B", italic="Sans-I", boldItalic="Sans-B")

ROYAL, NAVY, GOLD, GOLDL = colors.HexColor("#1A3FA0"), colors.HexColor("#0C1F5E"), colors.HexColor("#D4AF37"), colors.HexColor("#F2DC8C")
TINT, GOLDD, INK = colors.HexColor("#E8EDFA"), colors.HexColor("#8A6D0B"), colors.HexColor("#14213D")

S = dict(
    body=ParagraphStyle("body", fontName="Sans", fontSize=9.3, leading=13.2, textColor=INK, spaceAfter=5),
    h1=ParagraphStyle("h1", fontName="Serif-B", fontSize=19, leading=23, textColor=NAVY, spaceBefore=4, spaceAfter=8),
    h2=ParagraphStyle("h2", fontName="Serif-B", fontSize=12.5, leading=16, textColor=ROYAL, spaceBefore=10, spaceAfter=4),
    bullet=ParagraphStyle("bullet", fontName="Sans", fontSize=9.1, leading=12.6, textColor=INK, leftIndent=13, bulletIndent=2, spaceAfter=2.5),
    cell=ParagraphStyle("cell", fontName="Sans", fontSize=8.2, leading=10.6, textColor=INK),
    cellh=ParagraphStyle("cellh", fontName="Sans-B", fontSize=8.2, leading=10.6, textColor=GOLDL),
    code=ParagraphStyle("code", fontName="Mono", fontSize=6.5, leading=8.1, textColor=INK, backColor=colors.HexColor("#F4F6FC"),
                        borderColor=GOLD, borderWidth=0.6, borderPadding=5, leftIndent=4, rightIndent=4, spaceBefore=4, spaceAfter=9),
    cap=ParagraphStyle("cap", fontName="Sans-B", fontSize=8, leading=10, textColor=GOLDD, spaceBefore=4, spaceAfter=1),
)
c = lambda t: f'<font face="Mono" size="8.2" color="#0C1F5E">{xe(t)}</font>'
P = lambda t, s="body": Paragraph(t, S[s])
B = lambda t: Paragraph(t, S["bullet"], bulletText="•")


def code(text, width=122):
    out = []
    for ln in text.expandtabs(4).rstrip().splitlines():
        if len(ln) <= width:
            out.append(ln)
            continue
        ind = len(ln) - len(ln.lstrip())
        first, rest = ln[:width], ln[width:]
        out.append(first)
        for chunk in textwrap.wrap(rest, width - ind - 4, break_long_words=True, break_on_hyphens=False):
            out.append(" " * (ind + 4) + "↳ " + chunk)
    return Preformatted("\n".join(out), S["code"])


def tbl(rows, widths, head=True):
    data = [[Paragraph(str(x), S["cellh" if (head and i == 0) else "cell"]) for x in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if head else 0)
    st = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#D9DEEE")),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if head:
        st += [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("LINEBELOW", (0, 0), (-1, 0), 1.2, GOLD)]
    for i in range(2 if head else 1, len(rows), 2):
        st.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#F6F8FE")))
    t.setStyle(TableStyle(st))
    return t


src = lambda path: (ROOT / path).read_text(encoding="utf-8")
func = lambda name: inspect.getsource(getattr(pages, name))


def between(text, start, end):
    i = text.index(start)
    j = text.index(end, i)
    return text[i:j]


# ---------------------------------------------------------------- document with TOC + themed pages
class Doc(BaseDocTemplate):
    def afterFlowable(self, fl):
        if isinstance(fl, Paragraph) and fl.style.name in ("h1", "h2"):
            lvl = 0 if fl.style.name == "h1" else 1
            key = f"k{id(fl)}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(fl.getPlainText(), key, lvl, 0)
            self.notify("TOCEntry", (lvl, fl.getPlainText(), self.page, key))


def cover(cv, doc):
    w, h = A4
    cv.saveState()
    cv.setFillColor(NAVY); cv.rect(0, h * 0.42, w, h * 0.58, fill=1, stroke=0)
    cv.setFillColor(ROYAL); cv.rect(0, h * 0.42, 9 * mm, h * 0.58, fill=1, stroke=0)
    cv.setFillColor(GOLD); cv.rect(9 * mm, h * 0.42, 1.2 * mm, h * 0.58, fill=1, stroke=0)
    cv.setFillColor(GOLD); cv.rect(0, h * 0.42 - 4, w, 4, fill=1, stroke=0)
    cv.setFillColor(GOLDL); cv.setFont("Sans-B", 10); cv.drawString(25 * mm, h - 38 * mm, "SIP HOSPITAL · OUT-PATIENT DEPARTMENT")
    cv.setFillColor(colors.white); cv.setFont("Serif-B", 34)
    cv.drawString(25 * mm, h - 70 * mm, "Web Application")
    cv.setFillColor(GOLD); cv.drawString(25 * mm, h - 85 * mm, "Code Guide")
    cv.setFillColor(colors.HexColor("#C9D4F5")); cv.setFont("Sans", 11.5)
    for i, t in enumerate(["A page-by-page explanation of every line that builds", "the eleven web pages, the server behind them,",
                           "and the business rules each page enforces."]):
        cv.drawString(25 * mm, h - (105 + 6.5 * i) * mm, t)
    cv.setFillColor(INK); cv.setFont("Sans", 10)
    cv.drawString(25 * mm, h * 0.42 - 22 * mm, "Royal blue and gold theme · Python 3 standard library only · no external dependencies")
    cv.setFillColor(GOLDD); cv.setFont("Sans-B", 10)
    cv.drawString(25 * mm, h * 0.42 - 30 * mm, "Companion to DESIGN.md (business-rule register BR-01 to BR-28)")
    cv.restoreState()


def page(cv, doc):
    w, h = A4
    cv.saveState()
    cv.setFillColor(NAVY); cv.rect(0, h - 11 * mm, w, 11 * mm, fill=1, stroke=0)
    cv.setFillColor(GOLD); cv.rect(0, h - 11 * mm - 1.6, w, 1.6, fill=1, stroke=0)
    cv.setFillColor(GOLDL); cv.setFont("Serif-B", 9); cv.drawString(15 * mm, h - 7.4 * mm, "Sip Hospital OPD")
    cv.setFillColor(colors.HexColor("#C9D4F5")); cv.setFont("Sans", 8); cv.drawRightString(w - 15 * mm, h - 7.4 * mm, "Web Application Code Guide")
    cv.setStrokeColor(GOLD); cv.setLineWidth(0.8); cv.line(15 * mm, 11 * mm, w - 15 * mm, 11 * mm)
    cv.setFillColor(INK); cv.setFont("Sans", 8); cv.drawCentredString(w / 2, 6.5 * mm, f"Page {doc.page}")
    cv.restoreState()


doc = Doc(str(ROOT / "docs" / "Code_Guide.pdf"), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=20 * mm, bottomMargin=17 * mm,
          title="Sip Hospital OPD – Web Application Code Guide", author="Sip Hospital OPD project")
fr = Frame(15 * mm, 17 * mm, A4[0] - 30 * mm, A4[1] - 37 * mm, id="f")
doc.addPageTemplates([PageTemplate("cover", [Frame(25 * mm, 20 * mm, A4[0] - 50 * mm, 0.4 * A4[1] - 55 * mm)], onPage=cover),
                      PageTemplate("body", [fr], onPage=page)])
W = A4[0] - 30 * mm
story = [NextPageTemplate("body"), PageBreak()]
toc = TableOfContents()
toc.levelStyles = [ParagraphStyle("t0", fontName="Sans-B", fontSize=10, leading=15, textColor=NAVY, leftIndent=0),
                   ParagraphStyle("t1", fontName="Sans", fontSize=9, leading=12.5, textColor=INK, leftIndent=14)]
story += [Paragraph("Contents", ParagraphStyle("ct", parent=S["h1"])), toc, PageBreak()]

# ================================================================ 1. overview
story += [P("1. How the application is put together", "h1"),
          P("The web application is a thin, themed layer over the same rule-checked command engine used by the command-file runner. "
            "It deliberately contains <b>no business logic of its own</b>: every form on every page posts a real engine command "
            f"(for example {c('BOOK patient=P1 doctor=D1 slot=S19')}), and the engine either performs it or rejects it with a rule id such as BR-04. "
            "That is how all 28 business rules keep applying when someone uses the browser instead of a command file."),
          tbl([["File", "Role"],
               ["opd/web/server.py", "Standard-library HTTP server. Routes GET pages, turns form POSTs into commands, serves the CSS, sends security headers."],
               ["opd/web/pages.py", "Eleven page renderers plus small HTML helpers (form, table, card, layout). Every dynamic string is HTML-escaped."],
               ["opd/web/state.py", "One shared Hospital object, a lock, flash messages and the append-only command journal (persistence)."],
               ["opd/web/static/style.css", "The royal blue and gold theme, defined as CSS variables."],
               ["opd/web/rules.py", "The BR-01…BR-28 register shown on the Rules page."],
               ["opd/web/seed.cmd", "Starter doctors, patients, policy and price list loaded on first start."],
               ["opd/engine.py, scheduling.py, billing.py, insurance.py, reports.py", "The unchanged back-end: the single place where rules are enforced."]],
              [W * 0.34, W * 0.66]),
          P("Request lifecycle", "h2"),
          B(f"<b>View a page.</b> Browser sends {c('GET /queue')} → server looks up {c('pages.PAGES[\"/queue\"]')} → the function reads the live Hospital state and returns HTML → {c('layout()')} wraps it with header, menu, clock and flash messages."),
          B(f"<b>Do something.</b> A form sends {c('POST /act')} with a hidden {c('_verb')} (the command name), a hidden {c('_ret')} (the page to return to) and the visible fields. The server assembles one command line, runs it through {c('App.run')}, stores the result as a flash message and answers with an HTTP 303 redirect back to the page (the Post/Redirect/Get pattern, so refreshing never re-submits)."),
          B(f"<b>Persist.</b> Each successful state-changing command is appended to {c('data/journal.cmd')}. On start-up the journal is replayed, which rebuilds the exact state. The journal is itself a valid command file."),
          P("The simulated clock", "h2"),
          P("The hospital runs on a simulated clock shown at the top right of every page. Booking windows, cancellation fees and late-arrival rules all compare against it. "
            "It only moves forward (Dashboard → Hospital clock). On first start it begins at 08:00 on the day the server was first launched.")]

# ================================================================ 2. theme
css = src("opd/web/static/style.css")
story += [PageBreak(), P("2. The royal blue and gold theme", "h1"),
          P("All colours are declared once as CSS variables on :root and reused everywhere, so changing the brand is a one-line edit. "
            "Gold on royal blue is used for emphasis (header rule, buttons, table headers); gold text on white uses a darker gold (--gold-dark) to keep readable contrast."),
          tbl([["Variable", "Value", "Used for"],
               ["--royal / --royal-mid", "#1A3FA0 / #2A52BE", "Primary buttons, links, booked slots, big numbers"],
               ["--royal-dark", "#0C1F5E", "Header, menu bar, table headings, headings text"],
               ["--gold / --gold-light", "#D4AF37 / #F2DC8C", "Header rule, card top borders, action buttons, active menu underline"],
               ["--gold-dark", "#8A6D0B", "Gold text on light backgrounds (OVERBOOK slots, warning badges)"],
               ["--ivory / --royal-tint", "#FBF8EE / #E8EDFA", "Page background / light blue wash"],
               ["--ok / --bad", "#1F7A4D / #B3261E", "Success and error states only (never decorative)"]], [W * 0.26, W * 0.26, W * 0.48]),
          P("Theme tokens and header (excerpt of style.css)", "cap"), code(between(css, "/* Royal", "*{box-sizing")),
          P("Selected component rules", "cap"),
          code(between(css, ".card{", "table{") + between(css, ".slots{", "pre{")),
          P("How to read the slot colours", "h2"),
          B(f"{c('.slot')} outlined royal blue = a free regular slot; solid blue = booked; grey with strike-through = closed (doctor cancelled or slot pushed past roster end)."),
          B(f"{c('.slot.OVERBOOK')} uses a <b>dashed gold</b> border so the extra capacity is visible at a glance; once booked it fills gold. This mirrors BR-03/BR-04."),
          B(f"{c('.badge.b-STATUS')} classes colour appointment, bill and claim states consistently: blue = booked/free, gold = in progress, green = done/approved, red = cancelled/rejected."),
          B(f"{c('@media(max-width:640px)')} tightens padding for phones; tables scroll inside their card rather than breaking the page.")]

# ================================================================ 3. shared building blocks
story += [PageBreak(), P("3. Shared building blocks (pages.py)", "h1"),
          P("Every page is assembled from the same few helpers, which is why the eleven pages look and behave consistently.")]
for name, why in [("badge", "Coloured status pill. The status text is escaped and also becomes the CSS class."),
                  ("fld", "One labelled form control (text, number, date, time or select). Empty options are skipped; required fields get the HTML required attribute."),
                  ("form", "A complete POST form to /act. The hidden _verb is the engine command; _ret is where to return. The visible fields become key=value pairs."),
                  ("mini", "A one-button inline form for row actions such as Check in or Cancel. Extra keyword arguments become hidden inputs."),
                  ("table", "Builds an HTML table; numeric columns are right-aligned; shows 'Nothing here yet.' when empty."),
                  ("card", "A white panel with a gold top border and a serif heading."),
                  ("layout", "The page shell: header with brand and live clock, the gold-underlined menu, flash messages (success green, error red), the title and the footer.")]:
    story += [P(f"{name}()", "h2"), P(why), code(func(name))]
story += [P("The routing tables", "h2"),
          P("Pages are looked up by path, so adding a page means writing one function and adding one line to each table (plus a menu entry)."),
          code(inspect.getsource(pages).split("PAGES = {")[1].join(["PAGES = {", ""]).split("\n\n")[0] if False else "PAGES = {" + src("opd/web/pages.py").split("PAGES = {")[1])]

# ================================================================ 4. server
srv = src("opd/web/server.py")
story += [PageBreak(), P("4. The server (server.py)", "h1"),
          P("Built on Python's standard-library ThreadingHTTPServer, so there is nothing to install. A single re-entrant lock in App protects the shared Hospital state while requests are served on separate threads."),
          P("Response helpers and security headers", "h2"),
          code(between(srv, "        def send(", "        # ---------- GET")),
          B("<b>Content-Security-Policy</b> limits the page to its own stylesheet and a form-action to itself; inline script is allowed only because the Rules page has a small filter box."),
          B("<b>redirect()</b> refuses any target that does not start with a single slash, which prevents open-redirect abuse through the hidden _ret field."),
          B("Request bodies are capped at 1 MB."),
          P("GET: showing pages", "h2"), code(between(srv, "        def do_GET", "        # ---------- POST")),
          B(f"Static CSS and {c('/healthz')} (used by Docker/monitoring) are answered first, without touching Hospital state."),
          B(f"{c('/journal')} returns the command journal as plain text so it can be downloaded and replayed with the command-line runner."),
          B("A malformed query such as an invalid date raises ValueError; it is caught and shown as a flash error instead of a server error."),
          P("POST /act: turning a form into one rule-checked command", "h2"), code(between(srv, "            if path == \"/act\":", "            if path == \"/clock\":")),
          B(f"<b>Whitelist:</b> the verb must be a key of the engine's {c('HANDLERS')}; anything else is refused ({c('UNKNOWN_COMMAND')})."),
          B(f"<b>Field names</b> must match {c('^[a-z_]+$')}; names starting with an underscore are control fields and are never forwarded."),
          B(f"<b>Values</b> are joined (checkbox groups become comma lists such as {c('days=MON,TUE')}) and passed through {c('shlex.quote')}, so a value can never break out into a second argument or command."),
          B(f"The result (OK or the rule violation) becomes a flash message; the browser is redirected back with 303."),
          P("POST /clock and /console", "h2"), code(between(srv, "            if path == \"/clock\":", "            self.send(b\"Not found\"")),
          B("The clock has its own route because the CLOCK command takes positional arguments and offers four modes: set, sync to wall clock, +1 hour, next day 08:00."),
          B(f"The console runs a pasted script line by line through the same {c('App.run')}, returning a numbered transcript on the same page."),
          P("Persistence and flash messages (state.py)", "h2"), code(src("opd/web/state.py").split("class App:")[1].replace("\n    ", "\n", 1) if False else "class App:" + src("opd/web/state.py").split("class App:")[1]),
          B(f"{c('READ_ONLY')} commands are not journaled; every other successful command is appended with one write, so the journal is a complete, ordered history."),
          B("The first journal line records the start date, because the simulated clock must begin on the same day when the journal is replayed."),
          B("Replay ignores a line that no longer applies, so one bad historical line can never stop the server from starting.")]

# ================================================================ 5. pages
PG = [
 ("5.1 Dashboard  ·  /", "dashboard",
  "The control tower: key numbers for today, the schedule for today, and the hospital clock.",
  [["Hospital clock (set / sync / +1 h / next day)", "CLOCK", "BR-02 window rolls; BR-05/06/11/13 use the clock"]],
  ["Counts are computed from live state: appointments dated today excluding cancelled; 'Waiting now' = status CHECKED_IN; revenue sums the ledger but skips rows of kind GST, so it is net of tax.",
   "The clock form posts to /clock, not /act. The three extra buttons share one form and send a 'mode' value that the server turns into a CLOCK command.",
   "Today's schedule is sorted by slot start; emergencies (which have no slot) fall back to the current time so they still appear."]),
 ("5.2 Doctors and Rosters  ·  /doctors", "doctors",
  "Lists every doctor with their weekly roster and leave, and holds all doctor-side actions.",
  [["Add doctor", "ADD_DOCTOR", "-"], ["Add roster session (day checkboxes, break optional)", "ROSTER", "BR-01 slot 10/15/20; BR-03 overbook capacity"],
   ["Record leave", "LEAVE", "BR-01 slots removed; BR-14 offers to next 3 sessions"], ["Cancel session(s)", "DOCTOR_CANCEL", "BR-13 no fee; BR-14 offers + deposit refund"],
   ["Report running late", "DOCTOR_LATE", "BR-15 shift 20+ min, overbook or rebook"]],
  ["The roster column groups sessions that share the same hours, slot length and break, then lists their days together (for example 'MON,TUE,WED 09:00–13:00 · 15 min · break 11:00–11:15').",
   "The day checkboxes all have the name 'days'. The browser sends one value per ticked box; the server joins them with commas, which is exactly the engine's expected format.",
   "A slot length of 25 is refused by the engine (BR-01), not by the page, so the rule cannot be bypassed by editing the HTML."]),
 ("5.3 Slot Calendar  ·  /slots", "slots",
  "Shows one doctor's slots for one day as coloured chips, grouped by session, and lets staff click a free slot to book it.",
  [["Choose doctor/date (GET form)", "none (read only)", "BR-01, BR-03, BR-04 visible in the layout"]],
  ["The page reads h.by_day[(doctor, date)], the list the engine generated for the rolling 30-day window; nothing is generated in the page.",
   "Slots are grouped by session_key[2] (the session index) so a doctor with a morning and an evening roster gets two blocks, each headed by its hours and its regular/overbook counts.",
   "A FREE slot is an &lt;a&gt; link to the Appointments page with the doctor and slot id pre-filled; BOOKED/CLOSED slots are plain &lt;span&gt; elements that cannot be clicked.",
   "Prev/Next buttons simply change the date in the query string."]),
 ("5.4 Patients  ·  /patients", "patients",
  "Patient register with category, policy and contract; shows how many no-shows count in the last 90 days and whether a deposit now applies.",
  [["Register patient", "ADD_PATIENT", "BR-18 categories; BR-12 deposit flag shown"], ["Add corporate contract", "ADD_CONTRACT", "BR-18 per-contract discounts"]],
  ["The 'No-shows (90d)' column calls scheduling.recent_noshows, the same function the booking rule uses, so the page and the engine can never disagree about who owes a deposit (BR-12).",
   "Policy and contract drop-downs are filled from live state, so only existing policies and contracts can be chosen."]),
 ("5.5 Appointments  ·  /appointments", "appointments",
  "Everything about booking: online booking, walk-ins, emergencies, end-of-day close, the full appointment list with row actions, and rebooking offers.",
  [["Book online (slot id or date+time, kind)", "BOOK", "BR-04, BR-05, BR-06, BR-08, BR-12"], ["Walk-in", "WALKIN", "BR-07"], ["Emergency", "EMERGENCY", "BR-09"],
   ["Close day", "CLOSE_DAY", "BR-12 unattended → no-show"], ["Check in / Cancel / No-show / Reschedule (row buttons)", "CHECKIN, CANCEL, NOSHOW, RESCHEDULE", "BR-11, BR-13, BR-12, BR-27"],
   ["Accept offer", "ACCEPT_OFFER", "BR-14"]],
  ["Row buttons depend on status: only BOOKED appointments get actions, and Check in appears only when the appointment is dated today.",
   "Reschedule is an inline mini-form with a slot-id box; the engine books the new slot first and only then releases the old one (BR-27), so a failed reschedule changes nothing.",
   "Each open offer shows a drop-down of exactly the slots that were offered, one per upcoming session (BR-14).",
   "The booking form's 'Kind' drop-down lets staff choose OVERBOOK explicitly; the engine rejects it for patients who are not follow-ups or corporate (BR-04)."]),
 ("5.6 Day-of Queue  ·  /queue", "queue",
  "One card per doctor: who is in consultation, the live priority order, who has not arrived, and the running-late control.",
  [["Call next patient", "NEXT", "BR-10 order"], ["Complete", "COMPLETE", "needed before billing"], ["Check in / No-show", "CHECKIN, NOSHOW", "BR-11, BR-12"],
   ["Report late (per doctor)", "DOCTOR_LATE", "BR-15"]],
  ["The order comes from scheduling.queue_order, and each row's tier label comes from scheduling.tier: EMERGENCY, SENIOR 70+, PRE-BOOKED, WALK-IN / LATE (BR-09, BR-10).",
   "A pre-booked patient who arrived more than 15 minutes after their slot starts is shown as WALK-IN / LATE with a 'late' marker: they lose slot priority (BR-11) but a patient aged 70+ keeps the senior tier.",
   "The 'Call next' button appears only when nobody is in consultation, so a doctor cannot be assigned two patients at once.",
   "Running-late shifts are listed at the bottom as the notifications the engine generated for affected patients."]),
 ("5.7 Billing and Catalogue  ·  /billing", "billing",
  "Opens the bill for any live appointment, lets staff add lab, pharmacy and procedure items or packages, request cashless pre-authorisation, finalise, and file a reimbursement claim. Also holds the price list and packages.",
  [["Add item", "BILL_ADD", "BR-18, BR-19, BR-20"], ["Add package / mark item not performed", "BILL_PKG, BILL_SKIP", "BR-16, BR-17, BR-19"],
   ["Request cashless pre-auth", "PREAUTH", "BR-22, BR-23, BR-24, BR-25"], ["Finalise bill", "BILL_FINAL", "BR-21, BR-24, BR-26"],
   ["File reimbursement claim", "CLAIM", "BR-22 to BR-25"], ["Add item / package to catalogue", "ADD_ITEM, ADD_PACKAGE", "-"]],
  ["For an OPEN bill the page calls recompute() so totals always reflect the current price list, discounts and GST; a FINAL bill is shown as frozen.",
   "The table prints gross, discount, GST and total for each line, so the effect of a rule is visible: pharmacy lines show 0 discount for every category (BR-19); package lines show 0 discount; a refund line is negative.",
   "Which action cards appear depends on state: an OPEN bill offers add/package/pre-auth/finalise; a FINAL bill of an insured patient without a claim offers reimbursement.",
   "The claim card lists every deduction (excluded, waiting period, room-rent cap, limits) with its amount, which is the explanation an insurer desk needs."]),
 ("5.8 Insurance and Claims  ·  /insurance", "insurance",
  "Policy register with live balances, the claims list, and the rejection-reason summary.",
  [["Add policy", "ADD_POLICY", "BR-22 limits and co-pay; BR-23 room cap; BR-25 waiting periods"]],
  ["'On hold' is the amount reserved by open pre-authorisations; 'SI left' is sum insured minus used minus on hold, which is exactly what the next claim can draw on (BR-22, BR-24).",
   "The reasons box reuses reports.claims, so this page and the Reports page always agree."]),
 ("5.9 Reports  ·  /reports", "reports_page",
  "Utilisation, no-show rate, revenue by department and claim rejection reasons for an optional date range.",
  [["Apply range (GET form)", "none (read only)", "BR-28 report definitions"]],
  ["The page does no arithmetic. It calls the four functions in reports.py and shows their text tables inside a themed &lt;pre&gt; block, so the numbers have one source of truth.",
   "Blank 'From'/'To' mean all dates."]),
 ("5.10 Command Console  ·  /console", "console",
  "An advanced screen for pasting a whole command script (the same .cmd format as the command-line runner) and seeing a numbered transcript.",
  [["Run commands (POST /console)", "any engine command", "all rules - same engine"]],
  ["Lines are executed one by one through App.run; a failing line prints ERROR with its rule id and the next line still runs, exactly like run.py.",
   "The list of available commands is read from the engine's handler table, so it can never be out of date.",
   "'Download journal' links to /journal, the full history of state-changing commands."]),
 ("5.11 Business Rules  ·  /rules", "rules",
  "The searchable register BR-01 to BR-28 with the function that enforces each rule.",
  [["Filter box (browser-side)", "none", "documentation"]],
  ["The rows come from rules.py, which mirrors the table in DESIGN.md. The small script hides rows whose text does not contain what you type (for example 'GST' or 'BR-12').",
   "Because this is an inline script, the Content-Security-Policy allows inline scripts; nothing here sends data anywhere."]),
]
story += [PageBreak(), P("5. Page-by-page explanation", "h1"),
          P("For each page: its purpose, the forms it contains and the engine command and rules each one triggers, a short walk-through, and the page's complete source function exactly as it runs.")]
for i, (title, fn, purpose, forms, notes) in enumerate(PG):
    blk = [P(title, "h2"), P(purpose),
           tbl([["Form / control on the page", "Engine command", "Rule(s)"]] + forms, [W * 0.44, W * 0.26, W * 0.30]), Spacer(1, 4),
           P("How it works", "cap")] + [B(n) for n in notes] + [CondPageBreak(70 * mm), P(f"Source: pages.{fn}()", "cap")]
    story += [KeepTogether(blk[:3])] + blk[3:] + [code(func(fn))]
    if i < len(PG) - 1:
        story += [Spacer(1, 4)]

# ================================================================ 6. rules map
story += [PageBreak(), P("6. Which page enforces which rule", "h1"),
          P("The pages never re-implement a rule; they only expose the command that the engine checks. This map shows where in the browser each rule can be exercised.")]
rmap = [["BR-01", "Slot length 10/15/20, roster minus break and leave", "Doctors (Add roster, Leave); Slots"],
        ["BR-02 / BR-05", "30-day rolling window; online booking up to 30 days", "Dashboard (clock); Slots; Appointments (Book)"],
        ["BR-03 / BR-04", "20% OVERBOOK slots, follow-ups and corporate only", "Slots (dashed gold); Appointments (Book, kind)"],
        ["BR-06", "Same-day booking closes 2 h before session", "Appointments (Book)"],
        ["BR-07", "Walk-in takes next free or OVERBOOK slot", "Appointments (Walk-in)"],
        ["BR-08", "Follow-up within 14 days at 50% fee", "Appointments (visit type); Billing (consult line)"],
        ["BR-09 / BR-10 / BR-11", "Emergency first, seniors 70+, pre-booked, walk-ins; >15 min late loses slot priority", "Appointments (Emergency); Queue"],
        ["BR-12", "3 no-shows in 90 days → Rs 200 deposit, adjusted on bill", "Patients (deposit column); Appointments; Billing"],
        ["BR-13 / BR-14", "Cancellation fee window; doctor cancellation → offers", "Appointments (Cancel, offers); Doctors (Cancel session, Leave)"],
        ["BR-15", "20+ min late shifts slots; crossing roster end → OVERBOOK or reschedule", "Doctors; Queue (Report late)"],
        ["BR-16 / BR-17 / BR-19", "Package price replaces items; refund at list price; no extra discount", "Billing (Package, Mark not performed)"],
        ["BR-18 / BR-20 / BR-21", "Category discounts; GST rules; follow-up then discount", "Billing (bill table); Patients (categories)"],
        ["BR-22 to BR-25", "Claim formula, room-rent cap, pre-auth hold and cap, waiting periods", "Billing (Pre-auth, Claim); Insurance"],
        ["BR-26", "Deposit adjusted on the bill", "Billing (Finalise)"],
        ["BR-27", "Reschedule is atomic", "Appointments (Reschedule)"],
        ["BR-28", "Report definitions", "Reports; Insurance"]]
story += [tbl([["Rule", "What it says", "Where to try it"]] + rmap, [W * 0.18, W * 0.46, W * 0.36])]

# ================================================================ 7. run/deploy/security
story += [P("7. Running, deploying and securing it", "h1"),
          code("python -m opd.web                      # http://127.0.0.1:8000, journal in data/journal.cmd\n"
               "python -m opd.web --host 0.0.0.0 --port 8080 --journal /data/journal.cmd\n"
               "pip install . && opd-web                # installed console command\n"
               "docker build -t opd . && docker run -p 8000:8000 -v opd-data:/data opd"),
          B(f"Environment variables {c('HOST')}, {c('PORT')}, {c('OPD_JOURNAL')} and {c('OPD_START')} (start date for a fresh journal) mirror the command-line options."),
          B("<b>Escaping:</b> every dynamic value goes through html.escape before reaching the page, so a patient named with script tags is shown as text (covered by a test)."),
          B("<b>Command injection:</b> form values are shlex-quoted and verbs whitelisted; the engine itself parses with shlex."),
          B("<b>No login.</b> This build has no authentication or roles, so run it on a trusted network or behind a reverse proxy that adds sign-in. Authentication is the first thing to add before real patient data is used."),
          B("<b>Single process.</b> State lives in one Hospital object guarded by one lock; run one server process per journal file."),
          B("<b>Tests:</b> python -m unittest discover -s tests -t . runs 37 tests, including HTTP tests that start a real server, load every page and exercise BR-01, 04, 05, 06, 18, 19, 20 through the forms.")]

doc.multiBuild(story)
print("wrote", doc.filename)
