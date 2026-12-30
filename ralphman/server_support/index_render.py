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

#: Placeholder token carried by the workspace partials right after the
#: ``config.js`` script tag; ``_render_index`` substitutes a server-built
#: ``<script>`` tag for it. Ordering invariant: the injected call must run
#: after ``config.js`` has defined ``setAppConfig`` and before any module
#: that reads the config loads. Kept as a literal marker (not a partial) so
#: the substitution never re-scans injected content for partial markers.
APP_CONFIG_MARKER = "<!-- app-config -->"

#: Script template for the injected app config. ``%s`` is the
#: JSON-encoded client-facing config dict (see :func:`_client_config`);
#: ``setAppConfig`` in ``static/js/config.js`` is the single seam the
#: client reads it through.
APP_CONFIG_SCRIPT = '<script>setAppConfig(%s);</script>'

_logger = logging.getLogger("ralphman.index_render")


def _default_date_format():
    """Return the built-in default ``dateFormat`` value."""
    # ``settings.defaults`` resolves in both import styles: the repo's
    # dual-import convention makes ``settings`` importable whether the
    # caller put ralphman/ or the workspace root on sys.path.
    from settings.defaults import default_settings
    return default_settings()["dateFormat"]


def _client_config() -> dict:
    """Build the client-facing app config injected into the page.

    The dict carries every setting the client needs on the FIRST paint
    (it never fetches config). Today that is just ``dateFormat``; adding
    the next client-facing key is one line here plus its accessor in
    ``static/js/config.js``. The client-side counterpart is
    ``appConfigFromSettings`` (settings.js's live-apply path extracts
    the same keys from a fresh GET /api/settings payload).

    Best-effort: an unreadable settings file falls back to the defaults
    rather than breaking the page.
    """
    try:
        stored = paths.get_settings_store().load()
    except Exception:  # noqa: BLE001 - page render must never break
        _logger.debug("app-config injection: settings load failed; "
                      "falling back to the defaults", exc_info=True)
        stored = {}
    return {"dateFormat": stored.get("dateFormat", _default_date_format())}


def _app_config_script() -> str:
    """Build the injected app-config script tag (see :func:`_client_config`)."""
    return APP_CONFIG_SCRIPT % json.dumps(_client_config())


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

    A skeleton carrying the :data:`APP_CONFIG_MARKER` comment gets it
    replaced with an inline ``<script>`` tag calling ``setAppConfig()``
    with the client-facing config (:func:`_client_config`). The marker
    sits in the partials right after the ``config.js`` script tag, so
    the injected call runs once ``setAppConfig`` is defined and before
    any module that reads the config loads — the first consumer sees
    the configured values, not the defaults. The marker is substituted
    AFTER the partial pass, so injected content never re-scans for
    partial markers; skeletons without it (e.g. the control plane)
    render unchanged.
    """
    partials_dir = os.path.join(paths.STATIC_DIR, partials_subdir)
    with open(os.path.join(paths.STATIC_DIR, skeleton),
              encoding="utf-8") as fh:
        template = fh.read()

    def _substitute(match):
        return _read(partials_dir, match.group(1))

    template = PARTIAL_MARKER_RE.sub(_substitute, template)

    if APP_CONFIG_MARKER in template:
        template = template.replace(APP_CONFIG_MARKER, _app_config_script())

    return template.encode("utf-8")
