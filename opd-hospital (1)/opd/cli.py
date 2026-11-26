"""Console entry point: opd-run commands.cmd [--out file]   (also: python -m opd)."""
import argparse
import sys

from .engine import run_file, run_lines
from .core import Hospital


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="opd-run", description="Run an OPD command file ('-' reads stdin)")
    ap.add_argument("commands")
    ap.add_argument("--out", help="also write the transcript to this file")
    ap.add_argument("--strict", action="store_true", help="exit 1 if any command errored")
    args = ap.parse_args(argv)
    lines = []

    def emit(s):
        print(s)
        lines.append(s)

    if args.commands == "-":
        stats = run_lines(Hospital(), sys.stdin.read().splitlines(), emit)
    else:
        _, stats = run_file(args.commands, emit=emit)
    emit(f"\n-- {stats['ok']} ok, {stats['error']} errors")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return 1 if (args.strict and stats["error"]) else 0


if __name__ == "__main__":
    sys.exit(main())
