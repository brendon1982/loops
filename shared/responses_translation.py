"""Request-side translation for the Responses API client.

Mechanically extracted from :mod:`shared.responses_client`: the pure
OpenAI-shape -> Responses-wire translation helpers (content parts,
tool-result output, message translation, tool-spec flattening). The
client owns HTTP, the model cache, and the response normalisation;
this module owns only the wire translation, so each file stays small
and cohesive.
"""

from __future__ import annotations

import json


def content_parts(content) -> list[dict]:
    """Normalise OpenAI message content into Responses content parts.

    String content becomes a single ``{"type": "text", "text": ...}``
    part. Array content passes ``text`` parts through and translates
    ``image_url`` parts into ``input_image`` parts. ``input_image``
    parts REQUIRE a data URL (``data:<mime>;base64,<data>``): raw
    base64 is rejected by the wire (treated as a file path), so a
    non-data URL is skipped.
    """
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    parts: list[dict] = []
    for part in content or []:
        if not isinstance(part, dict):
            continue
        part_type = part.get("type")
        if part_type == "text":
            text = part.get("text") or ""
            if text:
                parts.append({"type": "text", "text": text})
        elif part_type == "image_url":
            url = (part.get("image_url") or {}).get("url") or ""
            if url.startswith("data:"):
                parts.append({"type": "input_image", "image_url": url})
    return parts


def tool_result_output(message: dict):
    """The ``function_call_output.output`` for one ``tool``-role message.

    A plain string result with no images stays a string. Images arrive
    in two shapes (the engines produce both): the ``attachments`` list
    (``{"name", "mime", "data"}`` dicts with ``data`` base64 — the
    in-turn tool message) and an OpenAI-style content array carrying
    ``image_url`` parts (the chat resume view rebuilds every message
    from its stored form). Either way the output becomes the content-
    ARRAY form the wire requires for image-bearing results: a ``text``
    part for the result text (omitted when empty) plus one
    ``input_image`` part per image, each carrying a data URL built
    from the attachment's mime and base64 (the wire does NOT parse a
    data URL embedded in a plain string output as an image).
    Unsupported entries (missing data) are skipped.
    """
    content = message.get("content") or ""
    attachments = message.get("attachments") or []
    if isinstance(content, list):
        parts = content_parts(content)
        if not attachments and all(p["type"] == "text" for p in parts):
            # Every image was skipped (non-data URLs) and no
            # attachments: the text parts alone keep the simple
            # string form.
            return "".join(p["text"] for p in parts)
        text = "".join(p["text"] for p in parts if p["type"] == "text")
        parts = [p for p in parts if p["type"] == "input_image"]
    else:
        # String content (with or without attachments) stays as text;
        # an empty string stays an empty string.
        text = content if isinstance(content, str) else ""
        if not attachments:
            return content
        parts = []
    for attachment in attachments:
        data = attachment.get("data") or ""
        if not data:
            continue
        media_type = attachment.get("mime") or "image/png"
        parts.append({"type": "input_image",
                      "image_url": f"data:{media_type};base64,{data}"})
    if len(parts) == 1 and parts[0]["type"] == "text":
        # Every image was skipped: the text part alone keeps the
        # simple string form.
        return parts[0]["text"]
    if text:
        parts.insert(0, {"type": "text", "text": text})
    return parts


def translate_messages(messages: list[dict]) -> tuple[list[dict], str]:
    """Translate OpenAI-shaped messages into Responses input items.

    Returns ``(items, instructions)``: ``instructions`` is the joined
    system text (empty when no system message is present — the field
    is omitted in that case). System messages are extracted;
    assistant ``tool_calls`` become ``function_call`` items;
    ``tool``-role messages become ``function_call_output`` items
    referencing ``call_id``.
    """
    system_parts: list[str] = []
    items: list[dict] = []
    for message in messages:
        role = message.get("role")
        if role == "system":
            content = message.get("content")
            if isinstance(content, str):
                if content:
                    system_parts.append(content)
            elif isinstance(content, list):
                for part in content_parts(content):
                    if part["type"] == "text":
                        system_parts.append(part["text"])
            continue
        if role == "assistant":
            parts = content_parts(message.get("content"))
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                arguments = function.get("arguments", "{}")
                if not isinstance(arguments, str):
                    arguments = json.dumps(arguments)
                items.append({
                    "type": "function_call",
                    "call_id": call.get("id") or "",
                    "name": function.get("name", ""),
                    "arguments": arguments,
                })
            if parts or not message.get("tool_calls"):
                items.append({"role": "assistant", "content": parts})
            continue
        if role == "tool":
            items.append({
                "type": "function_call_output",
                "call_id": message.get("tool_call_id") or "",
                "output": tool_result_output(message),
            })
            continue
        # user (and anything else): a plain user item.
        items.append({"role": "user",
                      "content": content_parts(message.get("content"))})

    return items, "\n\n".join(system_parts)


def translate_tools(tools: list[dict] | None) -> list[dict]:
    """Translate API-bound tool specs into the flat wire form.

    The Responses wire takes FLAT tool specs
    (``{"type": "function", "name", "description", "parameters"}``);
    the nested ``{"function": {...}}`` form is rejected. Callers pass
    specs already stripped of internal-only keys (via
    ``tools.core.api_spec``).
    """
    translated = []
    for tool in tools or []:
        function = tool.get("function") or {}
        entry = {"type": "function", "name": function.get("name", "")}
        if function.get("description"):
            entry["description"] = function["description"]
        entry["parameters"] = function.get("parameters") or {
            "type": "object", "properties": {}}
        translated.append(entry)
    return translated
