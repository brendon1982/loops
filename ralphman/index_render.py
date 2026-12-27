"""Index rendering (skeleton + partials).

Section extracted from ``server.py``. Assembles the
single-page app from ``static/index.html`` and its partials.
"""

from __future__ import annotations

import json
import logging
import os
import re

import paths

PARTIAL_MARKER_RE = re.compile(r"<!--\s*partial:\s*([^\s>]+?)\s*-->")

#: Placeholder token the workspace skeleton carries where the injected
#: config must appear; ``_render_index`` substitutes a server-built
#: ``<script>`` tag for it. Kept as a literal marker (not a partial) so
#: the substitution never re-scans injected content for partial markers.
DATE_FORMAT_MARKER = "<!-- date-format-config -->"

#: Script template for the injected date-format config. ``%s`` is the
#: JSON-encoded ``dateFormat`` setting; ``formatDate`` in
#: ``static/js/format.js`` reads ``window.__dateFormat``.
DATE_FORMAT_SCRIPT = '<script>window.__dateFormat = %s;</script>'

_logger = logging.getLogger("ralphman.index_render")


def _default_date_format():
    """Return the built-in default ``dateFormat`` value."""
    # ``settings.defaults`` resolves in both import styles: the repo's
    # dual-import convention makes ``settings`` importable whether the
    # caller put ralphman/ or the workspace root on sys.path.
    from settings.defaults import default_settings
    return default_settings()["dateFormat"]


def _date_format_script() -> str:
    """Build the injected date-format config script tag.

    Reads the current ``dateFormat`` setting so the assembled page
    carries the configured format on the FIRST paint (the client never
    fetches it). Best-effort: an unreadable settings file falls back to
    the default ("" = browser locale) rather than breaking the page.
    """
    default = _default_date_format()
    try:
        value = paths.get_settings_store().load().get("dateFormat", default)
    except Exception:  # noqa: BLE001 - page render must never break
        _logger.debug("date-format injection: settings load failed; "
                      "falling back to the default", exc_info=True)
        value = default
    return DATE_FORMAT_SCRIPT % json.dumps(value)


def _read(partials_dir: str, name: str) -> str:
    """Read one partial; rejects traversal-style names, raises on missing."""
    if ".." in name or "/" in name or "\\" in name:
        raise ValueError("Invalid partial name: %s" % name)
    full = os.path.join(partials_dir, name)
    if not os.path.isfile(full):
        raise OSError("Missing partial: %s" % name)
    with open(full, encoding="utf-8") as fh:
        return fh.read()


def _render_index(skeleton="index.html", partials_subdir="partials"):
    """Assemble an index page from a skeleton template and its partials.

    Reads the skeleton template from STATIC_DIR (default ``index.html``)
    and replaces each `<!-- partial: NAME -->` marker with the contents of
    STATIC_DIR/partials_subdir/NAME. Partial names are resolved against the
    partials directory only; names containing `..` or a path separator are
    rejected. Raises OSError/ValueError on failure so the caller can turn
    them into a 500.

    A skeleton carrying the :data:`DATE_FORMAT_MARKER` comment gets it
    replaced with an inline ``<script>`` tag injecting the current
    ``dateFormat`` setting (:func:`_date_format_script`) so the client
    renders dates in the configured format from the first paint. The
    marker is substituted AFTER the partial pass, so injected content
    never re-scans for partial markers; skeletons without it (e.g. the
    control plane) render unchanged.
    """
    partials_dir = os.path.join(paths.STATIC_DIR, partials_subdir)
    with open(os.path.join(paths.STATIC_DIR, skeleton),
              encoding="utf-8") as fh:
        template = fh.read()

    def _substitute(match):
        return _read(partials_dir, match.group(1))

    template = PARTIAL_MARKER_RE.sub(_substitute, template)

    if DATE_FORMAT_MARKER in template:
        template = template.replace(DATE_FORMAT_MARKER, _date_format_script())

    return template.encode("utf-8")
