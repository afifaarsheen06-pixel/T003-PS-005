import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path

from opd.web.server import make_handler
from opd.web.state import App

PAGES = ["/", "/doctors", "/slots", "/patients", "/appointments", "/queue", "/billing",
         "/insurance", "/reports", "/console", "/rules"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Web(unittest.TestCase):
    def setUp(self):
        cls = self
        cls.tmp = tempfile.TemporaryDirectory()
        cls.journal = str(Path(cls.tmp.name) / "j.cmd")
        cls.start = date(2026, 10, 14)                    # a Wednesday
        cls.app = App(cls.journal, cls.start)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.app))
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.op = urllib.request.build_opener(NoRedirect)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def get(self, path):
        with urllib.request.urlopen(self.base + path) as r:
            return r.status, r.read().decode()

    def act(self, verb, ret="/", **kw):
        data = urllib.parse.urlencode({"_verb": verb, "_ret": ret, **kw}).encode()
        try:
            self.op.open(urllib.request.Request(self.base + "/act", data))
        except urllib.error.HTTPError as e:
            assert e.code == 303
        return self.app.take_flash()[-1]

    # ------------------------------------------------------------------
    def test_all_pages_render_and_are_themed(self):
        for p in PAGES:
            code, html = self.get(p)
            self.assertEqual(code, 200, p)
            self.assertIn("/static/style.css", html)
            self.assertIn("Sip Hospital", html)
        _, css = self.get("/static/style.css")
        self.assertIn("--royal", css)
        self.assertIn("--gold", css)

    def test_rules_page_lists_all_28(self):
        _, html = self.get("/rules")
        for i in range(1, 29):
            self.assertIn(f"BR-{i:02}", html)

    def test_html_is_escaped(self):                       # XSS guard
        self.act("ADD_PATIENT", "/patients", id="PX", name="<script>alert(1)</script>", age="30", category="GENERAL")
        _, html = self.get("/patients")
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_unknown_verb_and_open_redirect(self):
        kind, msg = self.act("DROP_TABLE", "//evil.example")
        self.assertEqual(kind, "err")
        r = self.op.open  # redirect target must stay local
        data = urllib.parse.urlencode({"_verb": "SLOTS", "_ret": "//evil.example", "doctor": "D1", "date": "2026-10-15"}).encode()
        try:
            r(urllib.request.Request(self.base + "/act", data))
        except urllib.error.HTTPError as e:
            self.assertEqual(e.headers["Location"], "/")
        self.app.take_flash()

    def test_rules_enforced_through_forms(self):
        # BR-04: overbook only for follow-up / corporate
        k, m = self.act("BOOK", "/appointments", patient="P5", doctor="D1", date="2026-10-15", time="10:00", kind="OVERBOOK")
        self.assertEqual(k, "err"); self.assertIn("BR-04", m)
        k, m = self.act("BOOK", "/appointments", patient="P4", doctor="D1", date="2026-10-15", time="10:00", kind="OVERBOOK")
        self.assertEqual(k, "ok", m)
        # BR-06: same-day closes 2h before session
        k, m = self.act("BOOK", "/appointments", patient="P5", doctor="D1", date="2026-10-14", time="09:00")
        self.assertEqual(k, "err"); self.assertIn("BR-06", m)
        # BR-05: beyond 30 days has no slots
        k, m = self.act("BOOK", "/appointments", patient="P5", doctor="D1", date="2026-12-31", time="09:00")
        self.assertEqual(k, "err")
        # BR-01: slot length validated
        k, m = self.act("ROSTER", "/doctors", doctor="D1", days="MON", start="09:00", end="10:00", slot="25")
        self.assertEqual(k, "err"); self.assertIn("BR-01", m)

    def test_full_day_flow_and_billing(self):
        k, m = self.act("BOOK", patient="P3", doctor="D3", date="2026-10-15", time="10:00"); self.assertEqual(k, "ok", m)
        aid = re.search(r"(A\d+)", m).group(1)
        self.act("CLOCK" if False else "SLOTS", doctor="D3", date="2026-10-15")
        data = urllib.parse.urlencode({"d": "2026-10-15", "t": "10:00"}).encode()
        try:
            self.op.open(urllib.request.Request(self.base + "/clock", data))
        except urllib.error.HTTPError:
            pass
        self.app.take_flash()
        self.assertEqual(self.act("CHECKIN", appt=aid)[0], "ok")
        self.assertEqual(self.act("NEXT", doctor="D3")[0], "ok")
        self.assertEqual(self.act("COMPLETE", appt=aid)[0], "ok")
        self.act("BILL_ADD", appt=aid, item="LAB1", qty="1")
        self.act("BILL_ADD", appt=aid, item="PH2", qty="1")
        k, m = self.act("BILL_FINAL", appt=aid); self.assertEqual(k, "ok", m)
        _, html = self.get(f"/billing?appt={aid}")
        # STAFF: consult 250, lab 320, pharmacy 100 + 5% GST, no discount on pharmacy (BR-18/19/20)
        self.assertIn("675.00", html)
        _, rep = self.get("/reports")
        self.assertIn("GENERAL_MEDICINE", rep)

    def test_journal_replay_restores_state(self):
        self.act("ADD_DOCTOR", "/doctors", id="D9", name="Dr Replay", dept="ENT", fee="600")
        again = App(self.journal)                           # fresh process, same journal
        self.assertIn("D9", again.h.doctors)
        self.assertEqual(len(again.h.appts), len(self.app.h.appts))
        self.assertEqual(again.h.now, self.app.h.now)

    def test_console_runs_script(self):
        data = urllib.parse.urlencode({"script": "ADD_DOCTOR id=D8 name=X dept=ENT fee=1\nBOGUS"}).encode()
        with urllib.request.urlopen(self.base + "/console", data) as r:
            html = r.read().decode()
        self.assertIn("OK", html); self.assertIn("UNKNOWN_COMMAND", html)

    def test_bad_query_does_not_crash(self):
        code, html = self.get("/slots?date=not-a-date")
        self.assertEqual(code, 200)


if __name__ == "__main__":
    unittest.main()
