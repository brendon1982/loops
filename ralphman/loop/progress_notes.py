"""PROGRESS.md maintenance: appending sections.

Loop-only fallback, NOT a vendored copy: the production scheduler path
always passes a :class:`~ralphman.loop.progress_store.ProgressStore` and never
touches these file writers. They exist for standalone ``run_loop`` calls
without a store (CLI use, tests, ``tools/support/verify_log_exporter.py``).
"""

from __future__ import annotations

import sys
from pathlib import Path


def append_progress_section(progress_path: Path, section: str) -> None:
    try:
        existing = progress_path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        existing = ""
    except OSError as exc:
        print(f"[ralphman.loop] warning: could not read {progress_path}: {exc}", file=sys.stderr)
        return

    body = existing.rstrip()
    if body:
        body += "\n\n"
    body += section.strip() + "\n"
    try:
        progress_path.write_text(body, encoding="utf-8")
    except OSError as exc:
        print(f"[ralphman.loop] warning: could not write {progress_path}: {exc}", file=sys.stderr)



