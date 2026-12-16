"""Cheap, generic page-state summaries included in browser tool replies.

Every mutating tool concludes its text with a short state summary so
the agent sees what changed without a separate status call. The
summary is deliberately small and cost-bounded: it never walks the
full DOM tree (that would be an accessibility-tree dump, a different
feature) -- it asks the page a handful of single-shot questions and
formats the answers in a couple of lines.

What a summary contains
-----------------------
* the final URL and the page title;
* open ``<dialog>`` elements (tag + id) and a visible fixed-position
  overlay heuristic -- the two things agents most often need to know
  ("is a modal in the way?");
* the number of forms and input fields, the number of visible links,
  and the number of visible images.

Every query is best-effort: a page that refuses to answer (closed
context, crashed renderer, detached frame) yields an empty summary
rather than failing the tool call -- but the failure is always logged,
never swallowed silently.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

__all__ = ["page_state_summary", "summarize_state", "SUMMARY_JS"]

#: The maximum number of open-dialog descriptors kept in the summary.
#: (Interpolated into the JS probe at definition time; tests read the
#: baked value back through the constant to keep the two in sync.)
_MAX_DIALOGS = 3

#: Single JS expression (a thunk Playwright can call with no args) that
#: gathers everything the summary needs in one round trip.
SUMMARY_JS = """() => {
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const dialogs = Array.from(document.querySelectorAll('dialog[open]')).slice(0, %d)
    .map((d) => (d.id ? '#' + d.id : d.tagName.toLowerCase()));
  let overlay = false;
  for (const el of document.body ? document.body.querySelectorAll('*') : []) {
    const s = getComputedStyle(el);
    if ((s.position === 'fixed' || s.position === 'absolute')
        && parseInt(s.zIndex || '0', 10) >= 1000 && vis(el)) {
      overlay = true;
      break;
    }
  }
  const count = (sel) => Array.from(document.querySelectorAll(sel)).filter(vis).length;
  return {
    url: location.href,
    title: document.title,
    dialogs,
    overlay,
    forms: count('form'),
    inputs: count('input, textarea, select'),
    links: count('a[href]'),
    images: count('img'),
  };
}""" % _MAX_DIALOGS


def summarize_state(summary: Optional[dict]) -> str:
    """Format a raw :data:`SUMMARY_JS` payload into the reply lines."""
    if not summary:
        return "page state: unavailable"
    parts = []
    url = summary.get("url")
    title = summary.get("title")
    if title:
        parts.append("title: %s" % title)
    if url:
        parts.append("url: %s" % url)
    if summary.get("dialogs"):
        parts.append("open dialogs: %s" % ", ".join(summary["dialogs"]))
    if summary.get("overlay"):
        parts.append("modal overlay: visible")
    counts = []
    for key in ("forms", "inputs", "links", "images"):
        value = summary.get(key)
        if value:
            counts.append("%d %s" % (value, key))
    if counts:
        parts.append(", ".join(counts))
    return "page state: " + "; ".join(parts) if parts else "page state: empty document"


def page_state_summary(page: Any) -> str:
    """Return the short state summary line for ``page``.

    Never raises: a failed probe (page closed, navigation race, script
    error) is logged at debug and degrades to a single
    "unavailable" line -- a state summary is enrichment, not a
    reason to fail an otherwise successful tool call.
    """
    try:
        summary = page.evaluate(SUMMARY_JS)
    except Exception:
        logger.debug("page state summary probe failed", exc_info=True)
        return "page state: unavailable"
    return summarize_state(summary)
