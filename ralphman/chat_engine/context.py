#!/usr/bin/env python3
"""Chat context: system prompt, message building, and watch resolution.

Holds the prompt constants (:data:`CHAT_SYSTEM_PROMPT`,
:data:`COMPACT_TOOL_NOTE`, ...), the prompt/settings helpers
(:func:`chat_system_prompt`, :func:`api_key_from_env`,
:func:`stripped_tool_call_ids`), the message builder
(:func:`build_chat_messages`), the :class:`TurnCancelled` exception, and
the watch-placeholder / chat-context resolution helpers used by
:mod:`ralphman.chat_engine.turn`.
"""

from __future__ import annotations

import os
import sys

# The workspace root (parent of ``ralphman/``) holds the ``shared/``
# package; make it importable when the module is loaded directly.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

from shared.prompts import workspace_note  # noqa: E402
from shared.prompt_files import guidance_sections  # noqa: E402
from shared.skills import build_skill_listing  # noqa: E402
from tools.code.descriptions import supported_languages_text  # noqa: E402
from tools.core.registry_names import (  # noqa: E402
    has_board_tool,
    has_subagent_tool,
)
from tools.nudge import tool_precedence_nudge  # noqa: E402

# The prompt constants live in :mod:`ralphman.chat_engine.prompt_constants`
# (extracted so the message builder and the static prompt text are separate,
# cohesive modules). Re-exported here so every existing
# ``from ...chat_engine.context import X`` call site keeps working.
from ralphman.chat_engine.prompt_constants import (  # noqa: F401
    BOARD_GUIDANCE_NOTE,
    BULK_KILL_NOTE,
    CHAT_SYSTEM_PROMPT,
    CHAT_DUPLICATE_BLOCK_AT,
    CHAT_DUPLICATE_STOP_AT_DEFAULT,
    CHAT_DUPLICATE_WARN_AT,
    COMPACT_AT_PERCENT_DEFAULT,
    COMPACT_NUDGE_TEXT,
    COMPACT_TOOL_NOTE,
    COMPACT_TOOL_NOTE_PLACEHOLDER,
    STOPPED_DUPLICATE_REPLY,
    SUBAGENT_NOTE,
)

#: The compaction API-view modes: ``"strip"`` omits the compacted
#: tool results and the assistant groups that issued them; ``"placeholder"``
#: keeps every message in place and swaps each stripped tool result's
#: content for a pointer placeholder (the summary is NOT copied into
#: the rows — it survives once in the compact tool call's own
#: arguments and result). Resolved from the ``compactMode`` setting;
#: missing/malformed values resolve to :data:`COMPACT_MODE_STRIP`.
COMPACT_MODE_STRIP = "strip"
COMPACT_MODE_PLACEHOLDER = "placeholder"

#: The pointer content a placeholder-mode tool result carries. A
#: pointer, not a carrier: it deliberately does NOT embed the summary
#: (the summary already survives once in the compact tool call's own
#: arguments and result, which are never placeholdered).
PLACEHOLDER_CONTENT = (
    "[Earlier tool result replaced by compaction. "
    "See the compact tool call's summary.]"
)


def resolve_compact_mode(settings) -> str:
    """Return the ``compactMode`` value: ``"strip"`` or ``"placeholder"``.

    Only the exact string ``"placeholder"`` selects the placeholder
    view; missing, malformed, or any other value resolves to
    :data:`COMPACT_MODE_STRIP` so behavior with an unset or broken
    setting is exactly today's strip mode. The engine must never break
    a turn over a settings value.
    """
    value = (settings or {}).get("compactMode")
    if isinstance(value, str) and value.strip() == COMPACT_MODE_PLACEHOLDER:
        return COMPACT_MODE_PLACEHOLDER
    return COMPACT_MODE_STRIP


def _api_content(message: dict):
    """The API-view content for one stored message.

    A message with a non-empty ``attachments`` list becomes a multimodal
    content array: a ``{"type": "text", "text": ...}`` part for the
    message text (omitted when the text is empty) followed by one
    ``{"type": "image_url", "image_url": {"url": "data:<mime>;base64,<data>"}}``
    part per attachment. Messages without attachments keep their plain
    string content, unchanged.

    The builder is role-agnostic: user attachments (the multimodal user
    path) and tool attachments (a tool result's images, e.g. from
    ``read_image``) share this translation — the attachment dict shape
    (``{"name", "mime", "data"}``) is the same on both paths.
    """
    content = message.get("content") or ""
    attachments = message.get("attachments") or []
    if not attachments:
        return content
    parts = []
    if content:
        parts.append({"type": "text", "text": content})
    for attachment in attachments:
        parts.append({"type": "image_url",
                      "image_url": {"url": "data:%s;base64,%s"
                                     % (attachment.get("mime", ""),
                                        attachment.get("data", ""))}})
    return parts


def chat_system_prompt(settings: dict) -> str:
    """Return the system prompt for a chat turn.

    The prompt comes from the ``chatSystemPrompt`` setting; when the setting
    is missing or blank the built-in default is used instead.
    """
    prompt = str((settings or {}).get("chatSystemPrompt") or "").strip()
    return prompt or CHAT_SYSTEM_PROMPT

def api_key_from_env() -> str:
    """Same environment lookup the Ralph loop uses."""
    return os.environ.get("RALPH_API_KEY") or os.environ.get("OPENAI_API_KEY", "")


def _is_compacted_tool(message, compacted: set) -> bool:
    """True when this stored message is a tool result in ``compacted``.

    Shared by both API-view modes: strip mode omits the row (rule 1),
    placeholder mode swaps its content for the pointer placeholder.
    """
    tool_call_id = message.get("tool_call_id")
    return (message.get("role") == "tool"
            and tool_call_id is not None
            and str(tool_call_id) in compacted)


def stripped_tool_call_ids(compactions) -> set:
    """Return the set of tool-call ids marked compacted by ``compactions``.

    ``compactions`` is the list of recorded compactions from
    :meth:`chats.ChatStore.list_compactions` (each a dict with a
    ``tool_call_ids`` list). Missing/empty input yields an empty set;
    malformed entries are skipped defensively.
    """
    ids = set()
    for compaction in compactions or []:
        try:
            tool_call_ids = compaction.get("tool_call_ids") or []
        except AttributeError:
            continue
        ids.update(str(t) for t in tool_call_ids)
    return ids


def newest_attachment_seq(history: list[dict]):
    """The ``seq`` of the newest user message carrying attachments.

    Returns ``None`` when no user message in *history* carries a
    non-empty ``attachments`` list. Shared by the API-view strip rule
    (:func:`build_chat_messages`), the chat record's ``compacted``
    flagging (``ralphman/chat_api.py``) and the compact tool's summary
    note (``ralphman/chat_engine/tools_fn.py``) so all three agree on
    which message keeps its images.
    """
    newest = None
    for message in history or []:
        if message.get("role") != "user":
            continue
        if not (message.get("attachments") or []):
            continue
        newest = message.get("seq")
    return newest


def build_workspace_note(workspace=None) -> str | None:
    """Return the workspace-directory note, or ``None`` when unresolved
    (``workspace`` defaults to ``paths.ROOT_DIR``; no paths module or
    empty value means no note).
    """
    if workspace is None:
        try:
            import paths
            workspace = paths.ROOT_DIR
        except Exception:  # noqa: BLE001 - no paths module: no note
            return None
    return workspace_note(workspace) if workspace else None


def build_guidance_section(settings: dict = None,
                           workspace=None) -> str | None:
    """Return the ``## Project guidance`` section, or ``None`` when empty.

    Built from the ``promptFiles`` / ``projectGuidanceHint`` settings.
    The files are re-read on every call so edits between
    turns take effect immediately. The section is omitted entirely when
    ``promptFiles`` is empty or no listed file exists/is readable.
    """
    settings = settings or {}
    prompt_files = settings.get("promptFiles") or []
    if not prompt_files:
        return None
    if workspace is None:
        try:
            import paths
            workspace = paths.ROOT_DIR
        except Exception:  # noqa: BLE001 - no paths module: no injection
            return None
    try:
        limit = int(settings.get("promptFileLimit") or 8000)
    except (TypeError, ValueError):
        limit = 8000
    sections = guidance_sections(workspace, prompt_files, per_file_cap=limit)
    if not sections:
        return None
    parts = ["## Project guidance"]
    hint = str(settings.get("projectGuidanceHint") or "").strip()
    if hint:
        parts.append(hint)
    for header, content in sections:
        parts.append("### %s" % header)
        parts.append(content.strip())
    return "\n\n".join(parts)


def build_chat_messages(history: list[dict], settings: dict = None,
                        chat_context: str = None, compactions=None,
                        strip_compacted: bool = True,
                        workspace=None, tool_specs=None,
                        compact_mode: str = None) -> list[dict]:
    """Convert stored chat messages into API messages (system first).

    The system prompt is taken from the ``chatSystemPrompt`` setting (via
    :func:`chat_system_prompt`), so every new turn - including the first
    turn of a brand-new chat - flows the configured prompt to the model.

    ``chat_context`` is an optional extra line appended to the system
    message (the current chat's title and id). The classifier
    reuses this function without it, so its trimmed history is unaffected.

    ``tool_specs`` (optional) is the list of tool specs the chat
    registry offers; when given, the tool-precedence nudge is generated
    from them and appended after the compact-tool note (same append
    pattern), so it rides on every system message even when
    ``chatSystemPrompt`` is user-configured. Callers that do not pass
    it (the classifier's trimmed-history path) get no nudge. When the
    specs include a board tool, :data:`BOARD_GUIDANCE_NOTE` is also
    appended here (between the nudge and the guidance section), and
    when they include the subagent tool, :data:`SUBAGENT_NOTE` too,
    along with the level-1 skills listing (``shared.skills``);
    the same caller rules apply - no specs, no board note, no
    listing.

    ``compactions`` is the optional list of recorded compactions
    (see :meth:`chats.ChatStore.list_compactions`). Stripping the
    identification into behaviour was later simplified for
    all-or-nothing compaction: with ``strip_compacted`` on (the default)
    tool messages whose ``tool_call_id`` is in the compacted set are
    dropped from the API view, and the assistant messages whose
    ``tool_calls`` arrays become empty as a result are omitted too
    (unless they carry non-empty content). The stored transcript is
    never touched.

    Image strip rule (independent of the group rules above, layered on
    the same ``compactions`` input): when compactions exist, the image
    parts are stripped from the API view of every user message carrying
    attachments EXCEPT the newest one (``newest_attachment_seq``). A
    stripped user message keeps its text part; when its text is empty
    the whole message is omitted from the API list. The stored rows are
    never touched - only the API view.

    ``compact_mode`` selects the view for the compacted ids (see
    :func:`resolve_compact_mode` for the setting): ``COMPACT_MODE_STRIP``
    (the default, resolved from the ``compactMode`` setting when the
    parameter is ``None``) applies the strip/group rules below; ``
    COMPACT_MODE_PLACEHOLDER`` keeps EVERY message in place instead —
    each compacted tool result's content is swapped for the pointer
    placeholder (:data:`PLACEHOLDER_CONTENT`, never the summary text),
    the assistant messages keep their ``tool_calls`` entries intact
    (pairing is preserved by construction, so the group rules never
    run), and the image-strip rule is unchanged (images ride user
    messages, not tool rows). With no compactions both modes produce
    the plain unstripped view.

    Group rules (strip mode only):

    1. A stripped tool result's message is omitted from the API list.
    2. An assistant message whose ``tool_calls`` entries all point at
       stripped results loses those entries; when the array empties and
       the message's content is empty, the whole message is omitted.
       With all-or-nothing compaction this is the common
       case: one compaction covers every eligible group, so the
       "partially stripped" case does not arise in practice. The
       array is still edited down defensively when a recorded
       compaction covers only some of an assistant message's calls,
       so the API list stays group-consistent (the hard constraint:
       OpenAI-compatible endpoints reject orphan tool messages or
       orphan ``tool_calls`` entries).
    3. Tool results not in any compaction stay with their assistant
       message intact.
    4. The compact tool's own result message (carrying the summary) is
       never stripped: its ``tool_call_id`` is never in the compacted
       set (the compact tool never records its own group), so it keeps
       its assistant message intact by construction.
    """
    # The view mode for the compacted ids: resolved from the
    # ``compactMode`` setting when the caller did not pin it (the
    # turn plumbing passes the same resolution).
    if compact_mode is None:
        compact_mode = resolve_compact_mode(settings)
    system = chat_system_prompt(settings)
    # The compact-tool note rides on every system message, even
    # a user-configured prompt, so the model always knows the tool
    # exists (the user-initiated "compact this conversation" path).
    # The wording matches the mode actually in force: placeholder mode
    # keeps every message in place and carries a pointer in the stripped
    # rows, so its note must not claim the results are dropped.
    if compact_mode == COMPACT_MODE_PLACEHOLDER:
        system = system + "\n\n" + COMPACT_TOOL_NOTE_PLACEHOLDER
    else:
        system = system + "\n\n" + COMPACT_TOOL_NOTE
    # The bulk-kill rule rides on every system message too (same
    # append pattern): process cleanup is PID-scoped regardless of
    # what chatSystemPrompt says, because a name-pattern kill takes
    # down the user's processes, the running server, and other
    # agents' work (the loop prompt carries the same rule inline).
    system = system + "\n\n" + BULK_KILL_NOTE
    # The workspace-directory note rides on every system message too
    # (same append pattern) so the model knows the absolute location.
    workspace_note_text = build_workspace_note(workspace)
    if workspace_note_text:
        system = system + "\n\n" + workspace_note_text
    # The tool-precedence nudge rides on every system message too,
    # generated from the registry's actual tool specs (same append
    # pattern as the compact note).
    if tool_specs:
        nudge = tool_precedence_nudge(
            list(tool_specs), supported_languages_text())
        if nudge:
            system = system + "\n\n" + nudge
        # The board-usage guidance rides along only when the offered
        # tool set actually includes a board tool (same append
        # pattern). The board tools are chat-registry-only today;
        # registries without them (and the classifier path) get none.
        if has_board_tool(tool_specs):
            system = system + "\n\n" + BOARD_GUIDANCE_NOTE
        # The subagent note rides along only when the offered tool set
        # includes the subagent spawn tool (same append pattern and
        # gate rationale as the board note): loops and the classifier
        # path get none.
        if has_subagent_tool(tool_specs):
            system = system + "\n\n" + SUBAGENT_NOTE
        # The level-1 skills listing rides on its own condition: it
        # appears whenever there are skills to show, regardless of
        # the offered tool set (skills are not board knowledge). The
        # classifier's trimmed-history path passes no tool specs and
        # gets no listing. Re-read every turn (freshness like the
        # guidance section); ``None`` means nothing to show.
        skills_listing = build_skill_listing(
            settings, workspace=workspace)
        if skills_listing:
            system = system + "\n\n" + skills_listing
    # The project-guidance section rides on every system
    # message, even a user-configured prompt, and is re-read every turn
    # (same freshness as the compact note). Omitted when empty.
    guidance = build_guidance_section(settings, workspace=workspace)
    if guidance is not None:
        system = system + "\n\n" + guidance
    if chat_context:
        system = system + "\n\n" + chat_context
    messages = [{"role": "system", "content": system}]
    compacted = (stripped_tool_call_ids(compactions)
                 if strip_compacted and compactions else set())
    if not compacted:
        # No compactions: the plain path, unchanged from the
        # pre-stripping behavior.
        for message in history:
            entry = {"role": message["role"],
                     "content": _api_content(message)}
            if message.get("tool_calls"):
                entry["tool_calls"] = message["tool_calls"]
            if message.get("tool_call_id"):
                entry["tool_call_id"] = message["tool_call_id"]
            messages.append(entry)
        return messages

    if compact_mode == COMPACT_MODE_PLACEHOLDER:
        # Placeholder mode: every message keeps its place. A compacted
        # tool result's content becomes the pointer placeholder (never
        # the summary text — the summary survives once in the compact
        # tool call's own arguments and result), and assistant messages
        # keep their ``tool_calls`` entries untouched, so pairing is
        # preserved by construction and no group rule applies.
        keep_seq = newest_attachment_seq(history)
        for message in history:
            if _is_compacted_tool(message, compacted):
                # The row is placeholdered: its content (and any image
                # attachments it carried) is gone from the API view,
                # same as strip mode dropping the row entirely.
                messages.append({"role": "tool",
                                 "content": PLACEHOLDER_CONTENT,
                                 "tool_call_id": message["tool_call_id"]})
                continue
            if (message.get("role") == "user"
                    and message.get("attachments")
                    and message.get("seq") != keep_seq):
                # The image strip rule, unchanged in placeholder mode.
                text = message.get("content") or ""
                if not text.strip():
                    continue
                messages.append({"role": "user", "content": text})
                continue
            entry = {"role": message["role"],
                     "content": _api_content(message)}
            if message.get("tool_calls"):
                entry["tool_calls"] = message["tool_calls"]
            if message.get("tool_call_id"):
                entry["tool_call_id"] = message["tool_call_id"]
            messages.append(entry)
        return messages

    def _is_stripped(message) -> bool:
        """True when this stored tool result was compacted away."""
        return _is_compacted_tool(message, compacted)

    def _surviving_calls(message) -> list:
        """The assistant message's tool_calls minus the stripped ones."""
        calls = message.get("tool_calls") or []
        return [call for call in calls
                if str(call.get("id")) not in compacted]

    # Image strip rule: the newest user message with attachments keeps
    # its images; every older one loses its image parts in the API view
    # (the stored rows are never touched).
    keep_seq = newest_attachment_seq(history)

    def _stripped_user_content(message):
        """The text-only API content for a stripped user message.

        Returns ``None`` when the message must be omitted entirely (its
        text is empty once the image parts are gone).
        """
        text = message.get("content") or ""
        return text if text.strip() else None

    for message in history:
        if _is_stripped(message):
            # Rule 1: the compacted tool result is omitted entirely.
            continue
        if (message.get("role") == "user"
                and message.get("attachments")
                and message.get("seq") != keep_seq):
            # Image strip rule: images are gone from the API view; the
            # message survives only when it still carries text.
            text = _stripped_user_content(message)
            if text is None:
                continue
            messages.append({"role": "user", "content": text})
            continue
        if message.get("role") == "assistant" and message.get("tool_calls"):
            survivors = _surviving_calls(message)
            if not survivors:
                # Rule 2: every call's result was stripped. Drop the
                # whole message when its content is empty; keep it as a
                # plain message otherwise (content still matters).
                if not (message.get("content") or "").strip():
                    continue
                messages.append({"role": "assistant",
                                 "content": message.get("content") or ""})
                continue
            entry = {"role": "assistant",
                     "content": message.get("content") or ""}
            if len(survivors) == len(message["tool_calls"]):
                entry["tool_calls"] = message["tool_calls"]
            else:
                # Rule 3: edit the array down to the survivors.
                entry["tool_calls"] = survivors
            messages.append(entry)
            continue
        entry = {"role": message["role"],
                 "content": _api_content(message)}
        if message.get("tool_calls"):
            entry["tool_calls"] = message["tool_calls"]
        if message.get("tool_call_id"):
            entry["tool_call_id"] = message["tool_call_id"]
        messages.append(entry)
    return messages
# The cancel-context exception lives in :mod:`ralphman.chat_engine.cancel`
# (extracted so the message builder and the cancel semantics are
# cohesive modules). Re-exported here so every existing
# ``from chat_engine.context import TurnCancelled`` call site keeps working.
from ralphman.chat_engine.cancel import TurnCancelled  # noqa: F401,E402



# The parkable-call seam lives in :mod:`ralphman.chat_engine.park`
# (the registry of parkable tool names and the dangling-call history
# helpers). Re-exported / aliased here so every existing
# ``from chat_engine.context import ...`` call site keeps working.
from ralphman.chat_engine import park as _park  # noqa: E402

PARKABLE_TOOL_NAMES = _park.PARKABLE_TOOL_NAMES  # noqa: F401
WATCH_TOOL_NAMES = _park.WATCH_TOOL_NAMES  # noqa: F401
is_parkable_tool = _park.is_parkable_tool  # noqa: F401
is_watch_tool = _park.is_watch_tool  # noqa: F401


def _orphan_tool_calls(history: list[dict]) -> list[dict]:
    """Non-parkable dangling tool calls: the transcript-repair candidates.

    Thin alias over :func:`~ralphman.chat_engine.park.orphan_tool_calls`
    (the parkable-call seam lives in :mod:`ralphman.chat_engine.park`).
    """
    return _park.orphan_tool_calls(history)


def _dangling_watch_calls(history: list[dict]) -> list[dict]:
    """Every watch call in ``history`` that has no result yet.

    Thin alias over :func:`~ralphman.chat_engine.park.dangling_watch_calls`
    (the parkable-call seam lives in :mod:`ralphman.chat_engine.park`;
    the underscore name is kept so every existing
    ``from chat_engine.context import _dangling_watch_calls`` call
    site keeps working).
    """
    return _park.dangling_watch_calls(history)



def resolve_chat_context(store, chat_id: str) -> str:
    """Return the ``Current chat: "<title>" (id: <chat_id>)`` line.

    Resolved per turn from the store so a rename from a previous turn is
    reflected. When the lookup fails (chat vanished mid-turn) the line is
    omitted rather than breaking the turn.
    """
    try:
        chat = store.get_chat(chat_id)
        title = str(chat.get("title") or "").strip()
    except Exception:  # noqa: BLE001 - a vanished chat is not an error
        return ""
    return 'Current chat: "%s" (id: %s)' % (title, chat_id)
