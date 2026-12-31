"""Well-formedness validator for OpenAI-compatible message lists.

The hard contract every OpenAI-compatible endpoint enforces: every
assistant ``tool_calls`` entry must be answered by a ``role="tool"``
message carrying the same ``tool_call_id`` **later** in the same list,
and every ``role="tool"`` message must match some **preceding**
assistant ``tool_calls`` entry. Violations are "orphans" in both
directions; the endpoint rejects the whole request.

:func:`validate_messages` is the single mechanical implementation of
that invariant. It is a pure function: a linear scan over roles, ids,
and content *lengths* (never content text) — cheap enough to run on
every inference call.

Enforcement location — the chokepoint:
:func:`shared.api_router.chat` runs this validator on every message
list before dispatch, because all three inference paths (chat turns,
the loop engine, the classifier) flow through it. The router is
**log-and-continue** by design: it warns (with a message skeleton —
roles, ids, content lengths, never raw content) and dispatches anyway.
The router must not mutate a caller's message list — fixing the list
is the caller's contract, not the resolver's.

Self-heal decision: repairs (if any land in a chat-engine rebuild)
belong to the builder that produced the list, not here. With repairs
in place, the router warning becomes the tripwire that catches any
*future* regression on any path — it should never fire in healthy
operation, so a fire is always worth investigating.

Violation classes reported (each string names the offending ids):

1. **Orphan tool_calls entry** — an assistant announced a call id no
   tool message after the announcement answers.
2. **Orphan tool message** — a tool message's ``tool_call_id`` matches
   no preceding assistant announcement at all.
3. **Orphan tool message (ordering)** — a tool message whose id
   matches no announcement, but which sits inside an announcement
   window that a later message re-opens: some tool message after it
   still answers the same announcing assistant message. A plain
   class-2 orphan, diagnosed as an ordering break within a group.
   (Class 3 implies class 2 for that message; the class-3 wording is
   reported instead when it applies.)
"""

from __future__ import annotations


def _iter_calls(message):
    """The assistant message's tool_calls list, defensively typed."""
    calls = message.get("tool_calls") or []
    return calls if isinstance(calls, list) else []


def _call_ids(message):
    """The stringified call ids announced by one message, in order."""
    return [str(c.get("id")) for c in _iter_calls(message)
            if isinstance(c, dict) and c.get("id") is not None]


def _announce_index_before(messages, index):
    """The index of the nearest assistant message with tool_calls
    strictly before ``index``, or None when there is none or a
    non-tool/non-assistant message closes the window first."""
    for earlier in range(index - 1, -1, -1):
        message = messages[earlier]
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "assistant":
            if _iter_calls(message):
                return earlier
            return None
        if role == "tool":
            continue
        return None
    return None


def validate_messages(messages) -> list[str]:
    """Return the well-formedness violations in ``messages``.

    An empty list means well-formed. Each violation is a
    human-readable string naming the offending ``tool_call_id``(s) and
    the message indices involved. Input is never mutated.
    """
    violations: list[str] = []
    if not messages:
        return violations

    # Pass 1: every announcement (call id -> announcing index) and
    # every answer (answered id -> the tool-message indices carrying
    # it), so the per-message checks below stay linear.
    announcements: dict[str, int] = {}
    answers: dict[str, list[int]] = {}
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "assistant":
            for call_id in _call_ids(message):
                announcements[call_id] = index
        elif role == "tool":
            tool_call_id = message.get("tool_call_id")
            if tool_call_id is not None:
                answers.setdefault(str(tool_call_id), []).append(index)

    # Class 1: an announced call id that no LATER tool message
    # answers (a tool message carrying the id but sitting before the
    # announcement is still an orphan — the endpoint reads the list in
    # order).
    for call_id, announce_index in announcements.items():
        if not any(i > announce_index for i in answers.get(call_id, [])):
            violations.append(
                "orphan tool_calls entry: assistant message at index %d "
                "announced call id %r with no later tool message"
                % (announce_index, call_id))

    # Classes 2 and 3: walk the tool messages in order. A tool
    # message whose id matches no announcement is an orphan; when it
    # also sits inside an announcement window that a LATER message
    # re-opens (the window's announcing message has tool messages
    # after this one), the wording becomes the ordering variant.
    for index, message in enumerate(messages):
        if not isinstance(message, dict) or message.get("role") != "tool":
            continue
        tool_call_id = message.get("tool_call_id")
        key = str(tool_call_id) if tool_call_id is not None else None
        if key is not None and key in announcements:
            continue
        announce_index = _announce_index_before(messages, index)
        ordering = (announce_index is not None
                    and any(any(i > index for i in answers.get(cid, []))
                            for cid in _call_ids(
                                messages[announce_index])))
        if ordering:
            violations.append(
                "orphan tool message: tool message at index %d carries "
                "tool_call_id %r between an announcing assistant "
                "message (index %d) and its results, but the id matches "
                "no assistant tool_calls entry"
                % (index, tool_call_id, announce_index))
        else:
            violations.append(
                "orphan tool message: tool message at index %d carries "
                "tool_call_id %r with no preceding assistant tool_calls "
                "entry" % (index, tool_call_id))
    return violations


def message_skeleton(messages) -> list[dict]:
    """One compact, content-free entry per message: the diagnosis
    skeleton the chokepoint warning logs alongside the violations.

    Roles, tool-call ids, tool_call_ids, and content *lengths* only —
    never content text, so the warning stays safe to log while still
    identifying the offending ids.
    """
    skeleton: list[dict] = []
    for message in messages or []:
        if not isinstance(message, dict):
            skeleton.append({"role": None, "note": "not a dict"})
            continue
        entry: dict = {"role": message.get("role")}
        content = message.get("content")
        if isinstance(content, str):
            entry["content_len"] = len(content)
        elif isinstance(content, list):
            entry["content_parts"] = len(content)
        else:
            entry["content_len"] = len(content) if content else 0
        calls = _iter_calls(message)
        if calls:
            entry["tool_calls"] = [
                call.get("id") if isinstance(call, dict) else None
                for call in calls]
        if message.get("role") == "tool":
            entry["tool_call_id"] = message.get("tool_call_id")
        skeleton.append(entry)
    return skeleton
