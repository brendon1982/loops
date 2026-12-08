#!/usr/bin/env python3
"""Chat engine: runs a chat turn against the OpenAI-compatible API.

The chat uses the same tools as the Ralph loop (``tools.registry``) and the
same API settings (base URL, model) as the loop, read from the loop
settings file. The API key comes from the environment, exactly like the
loop (``RALPH_API_KEY`` / ``OPENAI_API_KEY``).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# The Ralph loop package and the tools registry live in the workspace root
# (the parent of ralphman/); make them importable when the server runs.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

CHAT_SYSTEM_PROMPT = (
    "You are a helpful assistant in the RalphMan chat. You have the same "
    "tools as the Ralph loop: run_command, read_file, write_file and "
    "edit_file. Use them when they help answer the user."
)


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


def build_chat_messages(history: list[dict], settings: dict = None) -> list[dict]:
    """Convert stored chat messages into API messages (system first).

    The system prompt is taken from the ``chatSystemPrompt`` setting (via
    :func:`chat_system_prompt`), so every new turn - including the first
    turn of a brand-new chat - flows the configured prompt to the model.
    """
    messages = [{"role": "system", "content": chat_system_prompt(settings)}]
    for message in history:
        entry = {"role": message["role"], "content": message.get("content") or ""}
        if message.get("tool_calls"):
            entry["tool_calls"] = message["tool_calls"]
        if message.get("tool_call_id"):
            entry["tool_call_id"] = message["tool_call_id"]
        messages.append(entry)
    return messages


class TurnCancelled(Exception):
    """Raised inside :func:`run_chat_turn` when the turn is cancelled."""


def run_chat_turn(*, store, chat_id: str, user_text: str, settings: dict,
                  workspace, shell, shell_kind: str, command_timeout: float,
                  max_output: int, api_key: str = None,
                  chat_fn=None, emit=None, should_cancel=None) -> dict:
    """Run one chat turn: user message, model turns, tool execution.

    ``chat_fn`` defaults to ``ralph.api.chat`` (the same function the loop
    uses) and can be replaced in tests. Returns the assistant reply text.

    ``emit(event_type, payload)`` is called for every lifecycle event
    (``turn_started``, ``message``, ``turn_completed``, ``turn_cancelled``,
    ``turn_error``); ``message`` events carry the stored message (with its
    ``seq``). ``should_cancel()`` is checked at the loop top and between
    tool calls; when it returns True the turn stops and raises
    :class:`TurnCancelled`. A ``cancel_check`` callable is passed to tool
    execution so in-flight ``run_command`` subprocesses are killed.
    """
    if chat_fn is None:
        import ralph
        chat_fn = ralph.chat
    workspace = Path(workspace)
    from tools.registry import execute_tool
    if api_key is None:
        api_key = api_key_from_env()
    if emit is None:
        emit = lambda event_type, payload: None  # noqa: E731
    if should_cancel is None:
        should_cancel = lambda: False  # noqa: E731

    def _add(role, content, **kwargs):
        """Persist one message and emit it as a ``message`` event.

        The event payload wraps the stored message with its ``chatId`` so
        subscribers of the shared stream can tell which chat it belongs to.
        """
        message = store.add_message(chat_id, role, content, **kwargs)
        emit("message", dict(message, chatId=chat_id))
        return message

    base_url = str(settings.get("baseUrl", "")).rstrip("/")
    model = str(settings.get("model") or "")
    if not model:
        model = _resolve_default_model(base_url, api_key)

    emit("turn_started", {"chatId": chat_id})
    _add("user", user_text)
    history = store.list_messages(chat_id)
    messages = build_chat_messages(history, settings)

    reply = ""
    # The chat does not limit how many tool-call rounds a turn may take:
    # the loop keeps running until the model returns a reply without tool
    # calls.
    while True:
        if should_cancel():
            emit("turn_cancelled", {"chatId": chat_id})
            raise TurnCancelled("Turn cancelled.")
        message = chat_fn(base_url, api_key, model, messages)
        content = (message.get("content") or "").strip()
        tool_calls = message.get("tool_calls") or []
        if tool_calls:
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": tool_calls,
            })
            _add("assistant", content, tool_calls=tool_calls)
            for call in tool_calls:
                if should_cancel():
                    emit("turn_cancelled", {"chatId": chat_id})
                    raise TurnCancelled("Turn cancelled.")
                call_id = call.get("id")
                name = call.get("function", {}).get("name", "")
                raw_arguments = call.get("function", {}).get("arguments") or "{}"
                try:
                    arguments = json.loads(raw_arguments)
                    if not isinstance(arguments, dict):
                        raise ValueError("arguments must be a JSON object")
                except (json.JSONDecodeError, ValueError) as exc:
                    result = "error: tool arguments are not valid JSON: %s" % exc
                else:
                    outcome = execute_tool(
                        name,
                        arguments,
                        workspace=workspace,
                        shell=shell,
                        shell_kind=shell_kind,
                        timeout=command_timeout,
                        max_output=max_output,
                        cancel_check=should_cancel,
                    )
                    result = outcome.result
                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": result,
                })
                _add("tool", result, tool_call_id=call_id)
            continue
        reply = content
        break

    _add("assistant", reply)
    emit("turn_completed", {"chatId": chat_id})
    return {"reply": reply}


def _resolve_default_model(base_url: str, api_key: str) -> str:
    """Pick the first model from /v1/models when no model is configured."""
    import ralph
    try:
        return ralph.resolve_model(base_url, api_key, "")
    except SystemExit as exc:
        raise ValueError(str(exc))