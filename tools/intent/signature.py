"""Top-level intent signature and duplicate-detection key."""

from __future__ import annotations

import hashlib
import json

from tools.intent.cards import board_intent
from tools.intent.cards import feature_intent
from tools.intent.shell import shell_intent


def intent_signature(name: str, arguments: dict,
                     shell_kind: str = "cmd") -> str:
    """Build the intent signature for one tool call.

    Falls back to the tool name plus a normalised command prefix when the
    command cannot be parsed, so the signature is always defined.
    """
    if name == "read_file" or name == "read_image":
        return f"read:{_norm_path(str(arguments.get('path', '')))}"
    if name == "write_file":
        return f"write:{_norm_path(str(arguments.get('path', '')))}"
    if name == "edit_file":
        return f"edit:{_norm_path(str(arguments.get('path', '')))}"
    if name == "search_file":
        path = str(arguments.get("path", "")).strip()
        pattern = str(arguments.get("pattern", ""))
        return f"search:{_norm_path(path) or '*'}:{pattern}"
    if name == "run_command":
        command = str(arguments.get("command", "")).strip()
        return shell_intent(command, shell_kind=shell_kind)
    if name.startswith("board_") or name.startswith("goal_"):
        return board_intent(name, arguments)
    if name.startswith("feature_") or name == "pipeline_events":
        return feature_intent(name, arguments)
    return f"other:{name}"


def canonical_json(arguments: dict) -> str:
    """Deterministic JSON text for an argument dict.

    Keys are sorted and separators are compact, so two calls with the same
    arguments in different key order produce identical text.
    """
    return json.dumps(
        arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


#: Tools exempt from the duplicate ladder: ``operation_key`` returns
#: ``None`` and the caller skips duplicate bookkeeping. ``progress_update``
#: is exempt because the progress record is expected to be updated once
#: per iteration with similar (sometimes identical) content — a repeated
#: identical update is the loop working as designed, not a duplicate
#: loop (see ``tools/progress_update.py``'s docstring).
_LADDER_EXEMPT_TOOLS = frozenset({"progress_update"})


def operation_key(name: str, arguments: dict,
                  shell_kind: str = "cmd") -> str | None:
    """Duplicate-detection key for one tool call.

    `run_command` uses the semantic intent signature, so commands that
    differ in text but touch the same target collapse to one intent. The
    board tools do the same (per-card and listing signatures), so
    repeated calls against the same card or column collapse to one
    intent. The structured file tools use an exact hash of the canonical
    arguments, so distinct operations (different line ranges, content, or
    edit hunks) get distinct keys even when the path matches.

    Tools in :data:`_LADDER_EXEMPT_TOOLS` return ``None``: they are
    exempt from the duplicate ladder entirely.
    """
    if name in _LADDER_EXEMPT_TOOLS:
        return None
    if name == "run_command" or name == "search_file" \
            or name.startswith("board_") \
            or name.startswith("goal_") \
            or name.startswith("feature_") or name == "pipeline_events":
        return intent_signature(name, arguments, shell_kind=shell_kind)
    digest = hashlib.sha256(canonical_json(arguments).encode("utf-8")).hexdigest()
    return f"{name}:{digest[:16]}"


def _norm_path(path: str) -> str:
    return path.strip().replace("\\", "/")
