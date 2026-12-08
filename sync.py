#!/usr/bin/env python3
"""Single entry point for campus-sync.

Examples:
    .venv/bin/python sync.py all
    .venv/bin/python sync.py boostcamp --login
    .venv/bin/python sync.py doctor
"""

from campus_sync.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
