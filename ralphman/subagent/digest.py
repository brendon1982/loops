#!/usr/bin/env python3
"""The bounded per-run digest appended to the parent chat on delivery.

When a parked chat's subagent batch finishes, the delivery layer
(:mod:`~ralphman.subagent.parking`) appends ONE tool result per
dangling subagent call. The result text is a digest of the run: the
terminal status, the ``subagent_report`` payload fields, the
iteration count, the run id (the transcript dialog's lookup key),
and a SHORT tail of the transcript.

Bounding discipline mirrors ``watch_dispatcher.message_text``: the
tail is character-capped and tail-first (the end of a run — the
final iteration's output — is what the parent needs), and every
optional section degrades to nothing rather than raising.
"""

from __future__ import annotations

#: Character cap for the transcript tail in one digest.
TAIL_MAX_CHARS = 1200

#: How many transcript rows the tail scan may consider (oldest
#: rows included are never reached — the scan walks backwards).
TAIL_MAX_ROWS = 20


def format_digest(run: dict, tail: str = "", *,
                  tail_max_chars: int = TAIL_MAX_CHARS) -> str:
    """Format one run's digest text. Pure; never raises.

    ``run`` is a run record (the store's dict shape: ``id``,
    ``status``, ``report``, ``error``, ``iterations``). ``tail`` is
    the pre-formatted transcript tail text (see :func:`format_tail`;
    the delivery layer fetches it best-effort). The digest leads
    with the status and the run id so the parent (and the future
    transcript dialog) can key on them.
    """
    run_id = str(run.get("id") or "")
    lines = ["Subagent run %s finished: status '%s' (run id: %s)."
             % (run.get("label") or "run", run.get("status") or "?",
                run_id)]
    iterations = run.get("iterations")
    if iterations:
        lines.append("Iterations: %d" % int(iterations))
    if run.get("error"):
        lines.append("Error: %s" % run["error"])
    report = run.get("report") or {}
    summary = str(report.get("summary") or "").strip()
    if summary:
        lines.append("")
        lines.append("Summary:")
        lines.append(summary)
    files = [str(f) for f in (report.get("files_touched") or []) if f]
    if files:
        lines.append("")
        lines.append("Files touched:")
        lines.extend("- %s" % f for f in files)
    tests = str(report.get("test_results") or "").strip()
    if tests:
        lines.append("")
        lines.append("Tests:")
        lines.append(tests)
    questions = [str(q) for q in
                 (report.get("open_questions") or []) if q]
    if questions:
        lines.append("")
        lines.append("Open questions:")
        lines.extend("- %s" % q for q in questions)
    tail = (tail or "").strip()
    if tail:
        if len(tail) > tail_max_chars:
            tail = "[...]\n" + tail[-tail_max_chars:]
        lines.append("")
        lines.append("Transcript tail:")
        lines.append(tail)
    return "\n".join(lines)


def format_tail(store, run_id: str, *,
                max_chars: int = TAIL_MAX_CHARS,
                max_rows: int = TAIL_MAX_ROWS) -> str:
    """The bounded transcript tail of a run (best-effort; "" on failure).

    Reads the run's last transcript rows (``list_subagent_messages``
    is oldest-first; the scan takes the last ``max_rows``), renders
    each row as ``role: content``, and walks backwards dropping rows
    until the rendered text fits ``max_chars`` — the newest rows are
    kept, the oldest dropped (tail-first bounding). A read failure
    returns ``""``: the digest is a hint, the run record is the
    record.
    """
    try:
        messages = store.list_subagent_messages(run_id)
    except Exception:  # noqa: BLE001 - the digest degrades to no tail
        return ""
    rendered = []
    total = 0
    for message in reversed(messages[-max_rows:]):
        content = str(message.get("content") or "").strip()
        if not content:
            continue
        line = "%s: %s" % (message.get("role") or "?", content)
        cost = len(line) + (1 if rendered else 0)
        if rendered and total + cost > max_chars:
            break
        rendered.append(line)
        total += cost
    rendered.reverse()
    return "\n".join(rendered)
