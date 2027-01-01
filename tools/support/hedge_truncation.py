"""The shared hedge-truncation helper for over-long rendered results.

ONE contract for every over-long-result path — the tool-policy chain's
cross-tool result ceiling (every tool's rendered result, including
command output and board/feature tool results) — so the call sites
cannot drift apart:

- measured in CHARACTERS (the unit every user-facing result cap uses;
  see ``toolPolicy.resultCeiling`` and ``compactSummaryMaxChars``);
- hedge split: the head keeps the first third of the ceiling, the tail
  keeps the rest (two-thirds minus the marker), and the middle is
  omitted behind an explicit marker — a caller tailing a stream (e.g.
  ``goal_events``, ``board_history``, command output) wants the newest
  content, so head-only truncation would be backwards;
- whole-line seams: the head cut trims back to the end of the last
  complete line and the tail cut extends forward to the start of the
  next one, so no line is cut mid-line; when no newline exists within
  a budget, that side falls back to a raw char cut at the budget;
- hard invariant: ``len(head) + len(tail) <= max_chars`` — the
  rendered total ``head + marker + tail`` may exceed the ceiling by
  at most one marker line (the seams move cuts to line boundaries;
  with ceilings in the thousands and markers under 100 chars, the
  overshoot is bounded and small).
"""

from __future__ import annotations

#: Default marker shape: the omitted count and the ceiling (with its
#: settings-path name) are visible to the reader.
DEFAULT_MARKER_TEMPLATE = (
    "\n... truncated: %d chars omitted (%s=%d) ...\n")

#: The default marker's settings-path name: the cross-tool result
#: ceiling's home in the ``toolPolicy`` block (the policy concept the
#: marker names — retired flat keys are never quoted).
DEFAULT_MARKER_SETTING = "toolPolicy.resultCeiling.chars"


def truncate_hedged(text, max_chars, marker_setting_name,
                    marker_template=DEFAULT_MARKER_TEMPLATE):
    """Return ``text`` capped to ``max_chars`` characters, hedge-style.

    ``None`` ceilings or ``None`` text pass through unchanged. At or
    under the ceiling the text is returned unchanged. Over the
    ceiling the result renders as ``head + marker + tail``:

    - head budget: ``max_chars // 3``;
    - tail budget: whatever of the ceiling the head and the marker
      leave — ``max_chars - len(marker) - head_budget`` (the marker's
      own length counts against the ceiling, same arithmetic as the
      original ``truncate_board_result`` docstring; the floor of 1
      keeps the tail side alive when the marker alone would eat the
      ceiling). The marker is rendered once with an upper-bound
      omitted count to learn its length; the digit count can only
      shrink once the real count is known, so the budgets stay stable.
    - head seam: the cut trims back to the end of the last ``\\n``
      within the budget (the head ends just after it), never
      exceeding the budget.
    - tail seam: the cut extends forward to the start of the line
      after the first ``\\n`` at or past the budget point, so the tail
      holds whole lines — at the cost of possibly exceeding its
      nominal budget (forward motion past the budget point).
    - fallback: a side whose budget region holds no newline at all
      (e.g. a giant single line) takes a raw char cut at its budget.

    Invariant: the retained content ``len(head) + len(tail)`` never
    exceeds ``max_chars`` (head <= its budget; the tail starts at or
    after its budget point), so the rendered total is at most the
    ceiling plus one marker line. Callers that need the TOTAL to fit
    the ceiling enforce that themselves (e.g. the board ceiling
    settings pick ceilings far above marker lengths).

    ``marker_template`` is applied as
    ``marker_template % (omitted, marker_setting_name, max_chars)``;
    ``marker_setting_name`` names the setting in the marker so each
    call site surfaces its own cap.
    """
    if max_chars is None or text is None:
        return text
    if len(text) <= max_chars:
        return text

    head_budget = max_chars // 3
    marker = marker_template % (len(text), marker_setting_name, max_chars)
    tail_budget = max(max_chars - len(marker) - head_budget, 1)

    head_cut = min(head_budget, len(text))
    seam = text.rfind("\n", 0, head_cut)
    if seam != -1:
        head_cut = seam + 1  # end AFTER the newline: last whole line
    head = text[:head_cut]

    tail_start = max(len(text) - tail_budget, 0)
    seam = text.find("\n", tail_start)
    if seam != -1:
        tail_start = seam + 1  # begin AFTER the newline: first whole line
    tail = text[tail_start:]

    omitted = len(text) - len(head) - len(tail)
    marker = marker_template % (omitted, marker_setting_name, max_chars)
    return head + marker + tail



def board_marker(result, max_chars,
                 marker_setting_name=DEFAULT_MARKER_SETTING):
    """Hedge-truncate a board/feature tool result at ``max_chars``.

    Thin call-site wrapper around :func:`truncate_hedged`: the default
    marker names the block key path (the policy concept) that caps the
    result.
    """
    return truncate_hedged(result, max_chars, marker_setting_name)
