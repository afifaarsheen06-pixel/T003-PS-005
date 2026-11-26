"""Shared application state: one Hospital, a command journal for persistence, and flash messages.

Every change goes through `App.run(line)`, i.e. through the same command engine the CLI uses,
so the web UI cannot bypass a business rule. Successful state-changing commands are appended to
an append-only journal and replayed at start-up (event-sourcing in its simplest form).
"""
from __future__ import annotations

import os
import threading
from datetime import date, datetime, time
from pathlib import Path

from ..core import Hospital, OPDError
from ..engine import execute

READ_ONLY = {"SLOTS", "QUEUE", "REPORT", "BILL_SHOW"}
SEED = Path(__file__).with_name("seed.cmd")


class App:
    def __init__(self, journal: str | None = None, start: date | None = None, seed: bool = True):
        self.lock = threading.RLock()
        self.flash: list = []
        self.journal = Path(journal) if journal else None
        start = start or date.fromisoformat(os.environ.get("OPD_START", date.today().isoformat()))
        if self.journal and self.journal.exists():
            lines = self.journal.read_text(encoding="utf-8").splitlines()
            if lines and lines[0].startswith("#START "):
                start = date.fromisoformat(lines[0].split()[1])
        else:
            lines = [f"#START {start.isoformat()}"]
            if seed:
                lines += [l for l in SEED.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
            if self.journal:
                self.journal.parent.mkdir(parents=True, exist_ok=True)
                self.journal.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.h = Hospital(now=datetime.combine(start, time(8, 0)))
        for l in lines[1:]:
            try:
                execute(self.h, l)
            except Exception:       # a journal line that no longer applies must not stop start-up
                pass

    def run(self, line: str):
        """Execute one command. Returns (ok, message). Journals successful state-changing commands."""
        line = " ".join(line.split())               # one physical line, no embedded newlines
        with self.lock:
            try:
                msg = execute(self.h, line)
            except (OPDError, ValueError, KeyError) as ex:
                return False, str(ex)
            except Exception as ex:                  # never let a bad request kill the server
                return False, f"INTERNAL: {type(ex).__name__}: {ex}"
            if self.journal and line.split()[0].upper() not in READ_ONLY:
                with self.journal.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            return True, msg

    def say(self, ok: bool, msg: str):
        with self.lock:
            self.flash.append(("ok" if ok else "err", msg))

    def take_flash(self):
        with self.lock:
            out, self.flash = self.flash, []
            return out
