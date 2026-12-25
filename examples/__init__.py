"""Runnable examples."""

import sys


def allow_any_character() -> None:
    """Replace characters an old console encoding lacks, so printing cannot lose a result."""
    sys.stdout.reconfigure(errors="replace")
