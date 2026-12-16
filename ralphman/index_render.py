"""Index rendering (skeleton + partials).

Section extracted from ``server.py``. Assembles the
single-page app from ``static/index.html`` and its partials.
"""

from __future__ import annotations

import os
import re

import paths

PARTIAL_MARKER_RE = re.compile(r"<!--\s*partial:\s*([^\s>]+?)\s*-->")


def _render_index(skeleton="index.html", partials_subdir="partials"):
    """Assemble an index page from a skeleton template and its partials.

    Reads the skeleton template from STATIC_DIR (default ``index.html``)
    and replaces each `<!-- partial: NAME -->` marker with the contents of
    STATIC_DIR/partials_subdir/NAME. Partial names are resolved against the
    partials directory only; names containing `..` or a path separator are
    rejected. Raises OSError/ValueError on failure so the caller can turn
    them into a 500.
    """
    partials_dir = os.path.join(paths.STATIC_DIR, partials_subdir)
    with open(os.path.join(paths.STATIC_DIR, skeleton), "r",
              encoding="utf-8") as fh:
        template = fh.read()

    def _substitute(match):
        name = match.group(1)
        if ".." in name or "/" in name or "\\" in name:
            raise ValueError("Invalid partial name: %s" % name)
        full = os.path.join(partials_dir, name)
        if not os.path.isfile(full):
            raise OSError("Missing partial: %s" % name)
        with open(full, "r", encoding="utf-8") as fh:
            return fh.read()

    return PARTIAL_MARKER_RE.sub(_substitute, template).encode("utf-8")
