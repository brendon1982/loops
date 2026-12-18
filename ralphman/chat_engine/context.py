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
from tools.code.descriptions import supported_languages_text  # noqa: E402
from tools.core.registry_names import has_board_tool  # noqa: E402
from tools.nudge import tool_precedence_nudge  # noqa: E402

# Single source of the default chat system prompt: ``defaults.py`` owns
# the text (where every other default lives, and where
# ``validate_settings`` guarantees it for file-backed settings); this
# module aliases it as a safety net for hand-built settings dicts that
# skip ``validate_settings`` (tests, the classifier's trimmed-history
# path). Same dual-import pattern as ``events_log`` / ``chat_classifier``:
# prefer the package-qualified module, fall back to the plain import.
try:
    from ralphman.settings.defaults import DEFAULTS as _DEFAULTS
except ImportError:
    from settings.defaults import DEFAULTS as _DEFAULTS

CHAT_SYSTEM_PROMPT = _DEFAULTS["chatSystemPrompt"]

#: The compact-tool note, appended to the system prompt after
#: the configured/default prompt so the model always knows the compact
#: tool exists - even when ``chatSystemPrompt`` is user-configured.
COMPACT_TOOL_NOTE = (
    "A compact tool is available for managing context: when the user "
    "asks to compact the conversation, or when a context-pressure "
    "nudge arrives, call it with a short summary. It drops all prior "
    "tool results and replaces them with your summary."
)

#: The board-usage guidance for the chat turn. This text is appended
#: to the system prompt (like :data:`COMPACT_TOOL_NOTE`) instead of
#: living in the default ``chatSystemPrompt``: the board tools are
#: always registered for the chat, but the default prompt is
#: user-overridable, so guidance folded into it would vanish whenever
#: a user configures ``chatSystemPrompt``. Appending keeps the board
#: contract in every system message regardless of the prompt.
#: :func:`build_chat_messages` appends it only when the offered tool
#: specs include a board tool; registries without board tools (and
#: the classifier's trimmed-history path) get nothing appended.
BOARD_GUIDANCE_NOTE = (
    "The shared task board organizes work as features and their child "
    "goals (cards). A goal moves through columns: backlog -> todo -> "
    "wip -> done/failed. You never move goals to wip or done yourself "
    "- the scheduler picks todo cards automatically and records the "
    "outcome. goal_stop is the manual lever: it cancels a running "
    "goal's loop. goal_update only works on backlog cards; goal_move "
    "out of a column the scheduler owns is refused.\n\n"
    "Every goal belongs to a feature (feature_id is required on "
    "goal_create). Features track the bigger lifecycle: draft -> "
    "running -> complete, with attention for trouble. "
    "When composing a feature, create it in draft with its goals in "
    "backlog (the scheduler only picks up todo cards), then flip the "
    "feature to running and the finished goals to todo once the "
    "composition is complete. A feature completes on its own once all "
    "of its goals are done; a failed goal under a running feature "
    "flags it for attention.\n\n"
    "Ordering between goals lives in links (depends_on/blocks), not "
    "prose: the scheduler skips a card until its depends_on links are "
    "done. Use goal_comment to steer the loop: comments you add are "
    "sent to the loop by default and reach the goal's next iteration, "
    "never the running one. board_search is the FTS entry point for "
    "finding cards, board_query for SQL-level inspection, board_stats "
    "for aggregates.\n\n"
    "Registering a goal_watch or feature_watch parks the turn: the "
    "call is executed, but no tool result is returned in it and the "
    "turn ends there - do not expect to continue after a watch call. "
    "When the watch condition fires, the dispatcher appends the "
    "result against that same call and starts a new turn; respond to "
    "the notification then. Never poll a watched condition - the "
    "watch is the mechanism. When you create or refine goals for work "
    "the scheduler should pick up, write the goal body as a complete "
    "brief: a verifiable objective, the concrete files/state involved, "
    "scope boundaries, and how completion is proven. The loop agent "
    "sees nothing but the card."
)

#: The context-pressure nudge. Injected as a user-style message
#: when the last known context usage reaches ``compactAtPercent`` of the
#: window and something is compactable. Advisory only: the model decides
#: whether to call the compact tool; the engine never force-compacts.
COMPACT_NUDGE_TEXT = (
    "Context is at {percent}% of the window. Call the compact tool to "
    "summarize and drop old tool results before continuing."
)

#: Fallback threshold when the ``compactAtPercent`` setting is missing or
#: invalid (the engine reads settings dicts that tests build by hand).
COMPACT_AT_PERCENT_DEFAULT = 80

# Chat duplicate ladder: warn/block match the loop, but the stop count is
# much higher so a user who legitimately repeats a command is not cut off.
CHAT_DUPLICATE_WARN_AT = 2
CHAT_DUPLICATE_BLOCK_AT = 3
CHAT_DUPLICATE_STOP_AT_DEFAULT = 8

STOPPED_DUPLICATE_REPLY = (
    "I stopped this turn because the same tool call kept returning the "
    "same result and was blocked repeatedly. Please rephrase the request "
    "or tell me what you expected, and I will try a different approach."
)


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
                        workspace=None, tool_specs=None) -> list[dict]:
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
    appended here (between the nudge and the guidance section); the
    same caller rules apply - no specs, no board note.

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

    Group rules:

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
    system = chat_system_prompt(settings)
    # The compact-tool note rides on every system message, even
    # a user-configured prompt, so the model always knows the tool
    # exists (the user-initiated "compact this conversation" path).
    system = system + "\n\n" + COMPACT_TOOL_NOTE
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
        # registries without them and the classifier path get none.
        if has_board_tool(tool_specs):
            system = system + "\n\n" + BOARD_GUIDANCE_NOTE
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

    def _is_stripped(message) -> bool:
        """True when this stored tool result was compacted away."""
        tool_call_id = message.get("tool_call_id")
        return (message.get("role") == "tool"
                and tool_call_id is not None
                and str(tool_call_id) in compacted)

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
class TurnCancelled(Exception):
    """Raised inside :func:`run_chat_turn` when the turn is cancelled."""


#: The tool names that park the turn (watch parking): a call to one of
#: these tools registers a watch subscription and the turn ends with
#: the call dangling until the dispatcher delivers the real result.
WATCH_TOOL_NAMES = ("goal_watch", "feature_watch")


def is_watch_tool(name) -> bool:
    """Whether ``name`` is a watch tool (the parking trigger)."""
    return name in WATCH_TOOL_NAMES


def _dangling_watch_calls(history: list[dict]) -> list[dict]:
    """Every watch call in ``history`` that has no result yet.

    Returns the list of call dicts (each with its ``id``) from *all*
    assistant messages whose ``tool_calls`` entry names a watch tool
    and has no matching ``tool``-role result yet (a dangling watch
    call). An empty list means the chat is not parked. Every assistant
    message is considered, not just the last: several watch calls may
    be parked across turns (the engine parks one turn per watch call,
    and a queued delivery appends results after all parked calls), and
    the chat stays parked until *none* remain.
    """
    answered = set()
    for message in history:
        if message.get("role") == "tool":
            tool_call_id = message.get("tool_call_id")
            if tool_call_id is not None:
                answered.add(str(tool_call_id))
    dangling = []
    for message in history:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            call_id = call.get("id")
            if not call_id:
                continue
            if str(call_id) in answered:
                continue
            name = (call.get("function") or {}).get("name", "")
            if is_watch_tool(name):
                dangling.append(call)
    return dangling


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
