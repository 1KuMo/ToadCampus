"""SoWeSign attendance windows, integrated from the original SoWeBot project.

The original read-only source lives outside this repository; a verbatim copy is
kept under ``vendor/sowebot/`` for provenance. This package provides a clean,
non-blocking client that only reports check-in windows: it never signs anything
automatically.
"""

from .models import AttendanceCourse, AttendanceSnapshot
from .service import run_sowebot

__all__ = ["AttendanceCourse", "AttendanceSnapshot", "run_sowebot"]
