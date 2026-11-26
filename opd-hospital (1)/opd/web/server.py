"""Standard-library HTTP server. GET renders pages; POST /act turns a form into one engine command."""
from __future__ import annotations

import argparse
import os
import re
import shlex
from datetime import date, datetime, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..engine import HANDLERS
from . import pages
from .state import App

STATIC = Path(__file__).with_name("static")
FIELD = re.compile(r"^[a-z_]+$")
MAX_BODY = 1_000_000


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        server_version = "SipOPD/1.0"

        def log_message(self, fmt, *a):     # quiet by default
            if os.environ.get("OPD_LOG"):
                super().log_message(fmt, *a)

        # ---------- helpers
        def send(self, body: bytes, ctype="text/html; charset=utf-8", code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'unsafe-inline'; form-action 'self'")
            self.end_headers()
            self.wfile.write(body)

        def redirect(self, to: str):
            if not to.startswith("/") or to.startswith("//"):      # no open redirects
                to = "/"
            self.send_response(303)
            self.send_header("Location", to)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def form(self) -> dict:
            n = min(int(self.headers.get("Content-Length") or 0), MAX_BODY)
            return parse_qs(self.rfile.read(n).decode("utf-8", "replace"), keep_blank_values=True)

        # ---------- GET
        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            path = u.path.rstrip("/") or "/"
            if path == "/static/style.css":
                return self.send((STATIC / "style.css").read_bytes(), "text/css; charset=utf-8")
            if path == "/healthz":
                return self.send(b"ok", "text/plain")
            with app.lock:
                if path == "/journal":
                    txt = app.journal.read_text(encoding="utf-8") if app.journal and app.journal.exists() else "# journal disabled\n"
                    return self.send(txt.encode(), "text/plain; charset=utf-8")
                if path == "/console":
                    body = pages.console(app, q)
                elif path in pages.PAGES:
                    try:
                        body = pages.PAGES[path](app, q)
                    except (ValueError, KeyError) as ex:             # e.g. a malformed ?date=
                        app.say(False, f"Bad request: {ex}")
                        body = "<p>That page could not be shown for the given inputs.</p>"
                else:
                    return self.send(pages.layout(app, "Not found", "", "<p>No such page.</p>").encode(), code=404)
                self.send(pages.layout(app, pages.TITLES[path], path, body).encode())

        # ---------- POST
        def do_POST(self):
            path = urlparse(self.path).path
            f = self.form()
            one = lambda k: (f.get(k) or [""])[0].strip()
            if path == "/act":
                verb = one("_verb").upper()
                ret = one("_ret") or "/"
                if verb not in HANDLERS:
                    app.say(False, f"UNKNOWN_COMMAND: {verb or '(none)'}")
                    return self.redirect(ret)
                parts = [verb]
                for k, vals in f.items():
                    if k.startswith("_") or not FIELD.match(k):
                        continue
                    v = ",".join(x.strip() for x in vals if x.strip())
                    if v:
                        parts.append(f"{k}={shlex.quote(v)}")
                ok, msg = app.run(" ".join(parts))
                app.say(ok, f"{verb}: {msg}")
                return self.redirect(ret)
            if path == "/clock":
                h = app.h
                mode = one("mode")
                if mode == "sync":
                    now = datetime.now().replace(second=0, microsecond=0)
                    d, t = max(now, h.now).strftime("%Y-%m-%d"), max(now, h.now).strftime("%H:%M")
                elif mode == "plus1h":
                    nxt = h.now.replace(second=0, microsecond=0) + __import__("datetime").timedelta(hours=1)
                    d, t = nxt.strftime("%Y-%m-%d"), nxt.strftime("%H:%M")
                elif mode == "nextday":
                    nxt = datetime.combine(h.now.date() + __import__("datetime").timedelta(days=1), time(8, 0))
                    d, t = nxt.strftime("%Y-%m-%d"), "08:00"
                else:
                    d, t = one("d"), one("t")
                ok, msg = app.run(f"CLOCK {shlex.quote(d)} {shlex.quote(t)}")
                app.say(ok, f"CLOCK: {msg}")
                return self.redirect("/")
            if path == "/console":
                script = (f.get("script") or [""])[0]
                out = []
                for n, raw in enumerate(script.splitlines(), 1):
                    if not raw.strip() or raw.strip().startswith("#"):
                        continue
                    ok, msg = app.run(raw)
                    out.append(f"[{n:03}] {raw.split()[0].upper():<13} {'OK   ' if ok else 'ERROR'} {msg}")
                with app.lock:
                    body = pages.console(app, {}, "\n".join(out) or "(no commands)", script)
                    return self.send(pages.layout(app, pages.TITLES["/console"], "/console", body).encode())
            self.send(b"Not found", "text/plain", 404)

    return H


def serve(host="127.0.0.1", port=8000, journal=None, start=None):
    app = App(journal, start)
    srv = ThreadingHTTPServer((host, port), make_handler(app))
    print(f"Sip Hospital OPD running on http://{host}:{port}  (journal: {journal or 'in-memory'})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return srv


def main(argv=None):
    ap = argparse.ArgumentParser(prog="opd-web", description="Run the Sip Hospital OPD web app")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--journal", default=os.environ.get("OPD_JOURNAL", "data/journal.cmd"),
                    help="append-only command journal ('' for in-memory)")
    a = ap.parse_args(argv)
    serve(a.host, a.port, a.journal or None)


if __name__ == "__main__":
    main()
