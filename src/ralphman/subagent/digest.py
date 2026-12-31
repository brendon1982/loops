#!/usr/bin/env python3
"""The bounded per-run digest appended to the parent chat on delivery.

When a parked chat's subagent batch finishes, the delivery layer
(:mod:`~ralphman.subagent.parking`) appends ONE tool result per
dangling subagent call. The result text is a digest of the run: the
terminal status, the ``subagent_report`` payload fields, the
iteration count, the run id (the transcript dialog's lookup key),
the brief anchor and waited lines, and a SHORT tail of the
transcript.

The two header lines let each digest self-identify when N digests
arrive in one resumed turn: ``Brief:`` quotes the first task line
(the batch anchor — the model does not have to correlate invisible
tool_call_ids against scrollback), ``Waited:`` states how long the
batch ran (the shared :mod:`shared.duration` helper). Both derive
from the run record; neither is ever fabricated.

Bounding discipline mirrors ``watch_dispatcher.message_text``: the
tail is character-capped and tail-first (the end of a run — the
final iteration's output — is what the parent needs), the brief
anchor is line-capped, and every optional section degrades to
nothing rather than raising.
"""

from __future__ import annotations

from ralphman.shared.duration import format_waited_line

#: Character cap for the transcript tail in one digest.
TAIL_MAX_CHARS = 1200

#: How many transcript rows the tail scan may consider (oldest
#: rows included are never reached — the scan walks backwards).
TAIL_MAX_ROWS = 20

#: Character cap for the quoted brief anchor line (an identity hint,
#: not the brief: longer text is truncated with an ellipsis).
BRIEF_MAX_CHARS = 120

#: The brief's task-section heading (same convention
#: :func:`ralphman.subagent.prompt.split_brief` splits on).
_TASK_HEADING = "## Task"


def _brief_anchor(run: dict) -> str:
    """The quoted first task line of the run's brief ("" when none).

    Mirrors :func:`ralphman.subagent.prompt.split_brief`'s
    convention: with a ``## Task`` heading the task section is the
    text below it, without one the whole brief is the task. The
    anchor is the first non-empty line of that section with its
    markdown list/bullet prefix stripped, quoted and capped at
    :data:`BRIEF_MAX_CHARS` (ellipsis when truncated). An empty or
    absent brief degrades to ``""`` — never raises.
    """
    text = str(run.get("brief") or "")
    index = text.find(_TASK_HEADING)
    task = text if index < 0 else text[index + len(_TASK_HEADING):]
    for line in task.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # Trivial list/bullet prefixes: numbered, "-"/"*" bullets,
        # and a bold lead-in ("**Do X:** rest").
        for prefix in ("- ", "* "):
            if stripped.startswith(prefix):
                stripped = stripped[len(prefix):].strip()
                break
        else:
            parts = stripped.split(".", 1)
            if (len(parts) == 2 and parts[0].strip().isdigit()
                    and parts[0].strip()):
                stripped = parts[1].strip()
        if stripped.startswith("**"):
            end = stripped.find("**", 2)
            if end > 0:
                stripped = stripped[end + 2:].strip()
        if stripped:
            if len(stripped) > BRIEF_MAX_CHARS:
                stripped = stripped[:BRIEF_MAX_CHARS - 1].rstrip() + "\u2026"
            return '"%s"' % stripped
    return ""


def _waited_line(run: dict) -> str:
    """The shared waited line for the run ("" when no anchors).

    Anchors are the run record's ``started``/``finished`` stamps;
    a missing finish (an interrupted/cancelled run) omits the line —
    the formatter never fabricates an end anchor.
    """
    return format_waited_line(run.get("started"), run.get("finished"),
                              run.get("finished"),
                              start_label="spawned", end_label="finished")


def format_digest(run: dict, tail: str = "", *,
                  tail_max_chars: int = TAIL_MAX_CHARS) -> str:
    """Format one run's digest text. Pure; never raises.

    ``run`` is a run record (the store's dict shape: ``id``,
    ``status``, ``report``, ``error``, ``iterations``, ``brief``,
    ``started``, ``finished``). ``tail`` is the pre-formatted
    transcript tail text (see :func:`format_tail`; the delivery
    layer fetches it best-effort). The digest leads with the status
    and the run id so the parent (and the future transcript dialog)
    can key on them, then the brief anchor and waited lines (either
    may be absent — the record may lack a brief or a finish stamp).
    """
    run_id = str(run.get("id") or "")
    lines = ["Subagent run %s finished: status '%s' (run id: %s)."
             % (run.get("label") or "run", run.get("status") or "?",
                run_id)]
    brief = _brief_anchor(run)
    waited = _waited_line(run)
    if brief or waited:
        lines.append("")
        if brief:
            lines.append("Brief: %s" % brief)
        if waited:
            lines.append(waited)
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
