#!/usr/bin/env python3
"""Usage: python run.py commands.cmd [--out result.txt] [--strict]"""
import sys
from opd.cli import main

if __name__ == "__main__":
    sys.exit(main())
