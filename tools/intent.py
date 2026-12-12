"""Intent signatures for semantic duplicate detection.

The loop breaker keys on an *intent signature* instead of exact command
text: the primary file(s) touched plus the operation kind. Two calls with
different text but the same intent (e.g. "append one CSS rule" repeated
178 times, or re-reading slices of the same file) collapse to the same
signature, so the existing warn/block/stuck ladder fires early.

`intent_signature()` works for every tool type:

* `read_file`  -> ``read:<path>``
* `write_file` -> ``write:<path>`` (mode is ignored; appending to the same
  file repeatedly is the same intent)
* `edit_file`  -> ``edit:<path>``
* `search_file` -> ``search:<path>:<pattern>`` where `<path>` is the
  searched path (or ``*`` when omitted, meaning workspace-wide) and
  `<pattern>` is the search pattern verbatim. Different patterns are
  genuinely different searches and must not collapse; the same pattern
  on the same path is the duplicate the ladder should catch.
* `run_command` -> the command is parsed into ``<kind>:<target>`` where
  kind is one of read/write/append/test/commit/other and target is the
  primary file or directory touched (or a normalised command prefix).
  Chained commands (``&&``, ``||``, ``;`` outside quotes) are split into
  segments; each segment is classified and the signatures are sorted and
  joined with ``+`` into a composite key, so chain order does not matter.
  A leading ``cd <path>`` segment is stripped (the tool already pins the
  working directory, so it carries no semantic weight). Pipes are not
  split: a pipeline is one logical operation keyed on its first command.
* board tools -> per-goal operations collapse to ``goal:<goal_id>``;
  listing operations collapse to ``board:list:<column-or-filter>``.
  The tool names are `goal_list`, `goal_read`, `goal_create`,
  `goal_update`, `goal_delete`, `goal_move`, `board_history`,
  `goal_events`, `board_query`, `board_stats`, `board_search`,
  `goal_tag`, `goal_link`, `goal_comment`, `goal_watch`.
* feature tools -> per-feature operations collapse to
  ``feature:<feature_id>``; listing operations collapse to
  ``feature:list:<status-or-filter>``. The tool names are
  `feature_create`, `feature_list`, `feature_read`, `feature_update`,
  `feature_delete`, `feature_pipeline`, `pipeline_events`,
  `feature_watch`.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex

# Words that are never the primary target of a command.
_NOISE_TARGETS = {
    "/",
    ".",
    "..",
    "-n",
    "-e",
    "-c",
    "-l",
    "-la",
    "-al",
    "/dev/null",
}

# Commands whose primary target is the repository, not a file.
_REPO_KIND_COMMANDS = {
    "git": {"commit", "add", "push", "pull", "merge", "rebase", "checkout", "switch"},
}

# File extensions that mark a test file.
_TEST_SUFFIXES = (
    "_test.py",
    ".test.py",
    "test_.py",
    "_test.js",
    ".test.js",
    "test_.js",
    "_test.ts",
    ".test.ts",
    "_spec.js",
    ".spec.js",
    "_spec.ts",
    ".spec.ts",
)

_TEST_RUNNERS = {
    "pytest",
    "unittest",
    "python",
    "python3",
    "node",
    "npm",
    "npx",
    "jest",
    "mocha",
    "go",
    "cargo",
    "mvn",
    "gradle",
}

_READ_COMMANDS = {"cat", "head", "tail", "less", "more", "bat"}
_WRITE_COMMANDS = {"touch", "mkdir", "rmdir", "rm", "cp", "mv", "ln"}
_APPEND_COMMANDS = {"tee"}

# `python -m <module>` style invocations.
_PYTHON_MODULE_RE = re.compile(r"^-m$")


def _looks_like_path(token: str) -> bool:
    token = token.strip("\"'")
    if not token or token in _NOISE_TARGETS:
        return False
    if token.startswith("-"):
        return False
    if re.fullmatch(r"[A-Za-z]:[\\/].*", token):
        return True
    if re.search(r"[./\\]", token):
        return True
    # Bare names with a file extension (test_ralph, run-all.js, data.jsonl).
    return bool(re.search(r"\.[A-Za-z][\w]*$", token))


def _classify_shell(tokens: list[str]) -> tuple[str, str]:
    """Classify a parsed shell command line into (kind, target)."""
    if not tokens:
        return "other", ""

    # Strip leading environment assignments (FOO=bar cmd ...).
    while tokens and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tokens[0]):
        tokens = tokens[1:]
    if not tokens:
        return "other", ""

    # Strip leading sudo/env wrappers.
    while tokens[0] in {"sudo", "env"}:
        tokens = tokens[1:]
    if not tokens:
        return "other", ""

    program = tokens[0]
    rest = tokens[1:]

    # `python -m module ...`
    if program in {"python", "python3"} and rest and _PYTHON_MODULE_RE.match(rest[0]):
        module = rest[1] if len(rest) > 1 else ""
        if _is_test_module(module):
            target = _first_path(rest[2:])
            if not target:
                # `python -m unittest test_ralph`: the first non-flag
                # argument names the test module/target.
                target = next(
                    (t.strip("\"'") for t in rest[2:] if not t.startswith("-")),
                    module,
                )
            return "test", target
        return "other", module or program

    # `python -c "..."` / `node -e "..."`: the primary target is the first
    # file path mentioned inside the inline script.
    if program in {"python", "python3", "node"} and rest and rest[0] in {"-c", "-e"}:
        script = rest[1] if len(rest) > 1 else ""
        match = re.search(r"[\w./\\-]+\.[A-Za-z][\w]*", script)
        target = match.group(0).replace("\\", "/") if match else ""
        return "read", target or program

    if program in _READ_COMMANDS:
        target = _first_path(rest)
        return "read", target or program

    if program in _APPEND_COMMANDS:
        target = _first_path(rest)
        if not target:
            target = _redirect_target(rest)
        return "append", target or program

    # Any command with an output redirection targets that file.
    redirect = _redirect_target(rest)
    if redirect:
        return "append", redirect

    if program in _WRITE_COMMANDS:
        target = _first_path(rest)
        return "write", target or program

    if program == "git":
        sub = rest[0] if rest else ""
        if sub in _REPO_KIND_COMMANDS["git"]:
            return ("commit" if sub == "commit" else "other"), "repo"
        if sub == "diff":
            return "read", "repo"
        if sub == "log":
            return "read", "repo"
        if sub == "status":
            return "read", "repo"
        return "other", "repo"

    if program in {"ls", "dir", "find", "grep", "rg", "tree", "wc", "stat", "file"}:
        target = _first_path(rest)
        return "read", target or program

    if program in _TEST_RUNNERS:
        target = _first_path(rest)
        if target and _is_test_path(target):
            return "test", target
        if program in {"pytest", "jest", "mocha"}:
            return "test", target or program
        # python/node/npm without a test path: generic runner.
        return "other", target or program

    return "other", program


_REDIRECT_RE = re.compile(r"^(?:\d*>>?|<)\s*(.*)$")


def _redirect_target(tokens: list[str]) -> str:
    """Target of an output redirection token like `>>file` or `>> file`."""
    for index, token in enumerate(tokens):
        match = _REDIRECT_RE.match(token)
        if not match:
            continue
        target = match.group(1).strip().strip('"').strip("'")
        if not target and index + 1 < len(tokens):
            target = tokens[index + 1].strip().strip('"').strip("'")
        if target:
            return target.replace("\\", "/")
    return ""


def _is_test_module(module: str) -> bool:
    lowered = module.lower()
    return "test" in lowered


def _is_test_path(path: str) -> bool:
    lowered = path.lower().replace("\\", "/")
    if any(lowered.endswith(suffix) for suffix in _TEST_SUFFIXES):
        return True
    parts = lowered.split("/")
    return "tests" in parts or "test" in parts


def _first_path(tokens: list[str]) -> str:
    """First token that looks like a file path, normalised to forward slashes."""
    for token in tokens:
        if token.startswith("-"):
            continue
        if _looks_like_path(token):
            return token.strip("\"'").replace("\\", "/")
    return ""


# Goal tools whose intent signature is per-goal (`goal:<goal_id>`),
# plus the board-wide per-goal tool `board_history`. Everything else in
# the board tool set is a listing operation
# (`board:list:<column-or-filter>`). Kept in sync with
# `tools/core/registry_names.py::GOAL_CARD_TOOLS`.
GOAL_CARD_TOOLS = frozenset({
    "goal_read",
    "goal_update",
    "goal_delete",
    "goal_move",
    "board_history",
    "goal_tag",
    "goal_link",
    "goal_comment",
    "goal_watch",
})


# Feature tools whose intent signature is per-feature
# (`feature:<feature_id>`); the rest are listing operations
# (`feature:list:<status-or-filter>`). Kept in sync with
# `tools/core/registry_names.py::FEATURE_CARD_TOOLS`.
FEATURE_CARD_TOOLS = frozenset({
    "feature_read",
    "feature_update",
    "feature_delete",
    "feature_pipeline",
    "feature_watch",
})


def feature_intent(name: str, arguments: dict) -> str:
    """Intent signature for one feature tool call.

    Per-feature operations (read/update/delete/pipeline) collapse to
    ``feature:<feature_id>``: repeated calls against the same feature
    are the same intent regardless of the other arguments. Listing
    operations (list/create) collapse to
    ``feature:list:<status-or-filter>`` where the filter is the first of
    ``status`` or ``title`` present, or ``all`` when none is given.
    """
    if name in FEATURE_CARD_TOOLS:
        feature_id = str(arguments.get("feature_id", "")).strip()
        return f"feature:{feature_id or 'unknown'}"
    if name == "pipeline_events":
        # The transcript is scoped to one run/step, not a feature id.
        run_id = str(arguments.get("run_id", "")).strip()
        step_id = str(arguments.get("step_id", "")).strip()
        return f"pipeline_events:{run_id or 'unknown'}:{step_id or 'unknown'}"
    for key in ("status", "title"):
        value = str(arguments.get(key, "")).strip()
        if value:
            return f"feature:list:{value}"
    return "feature:list:all"


def board_intent(name: str, arguments: dict) -> str:
    """Intent signature for one board tool call.

    Per-goal operations (read/update/delete/move/history/tag/link/
    comment/watch) collapse to ``goal:<goal_id>``: repeated calls
    against the same goal are the same intent regardless of the other
    arguments. Listing operations (list/create/query/stats/search/events)
    collapse to ``board:list:<column-or-filter>`` where the filter is the
    first of ``column``, ``tag``, ``query``, or ``search`` present, or
    ``all`` when none is given.
    """
    if name in GOAL_CARD_TOOLS:
        goal_id = str(arguments.get("goal_id", "")).strip()
        return f"goal:{goal_id or 'unknown'}"
    for key in ("search", "query", "tag", "column"):
        value = str(arguments.get(key, "")).strip()
        if value:
            return f"board:list:{value}"
    return "board:list:all"


def intent_signature(name: str, arguments: dict) -> str:
    """Build the intent signature for one tool call.

    Falls back to the tool name plus a normalised command prefix when the
    command cannot be parsed, so the signature is always defined.
    """
    if name == "read_file":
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
        return shell_intent(command)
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


def operation_key(name: str, arguments: dict) -> str | None:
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
        return intent_signature(name, arguments)
    digest = hashlib.sha256(canonical_json(arguments).encode("utf-8")).hexdigest()
    return f"{name}:{digest[:16]}"


# Chain separators outside quotes: `&&`, `||`, `;`. `|` is deliberately
# excluded: a pipeline is one logical operation, keyed on its first
# command (the existing behaviour).
_CHAIN_SPLIT_RE = re.compile(r"&&|\|\||;")


def _split_chain(command: str) -> list[str]:
    """Split a command on ``&&``/``||``/``;`` outside quotes.

    Quote state is tracked manually so separators inside single or double
    quotes (``echo "a && b"``) never split. Unterminated quotes fall back
    to treating the rest of the command as unquoted.
    """
    segments: list[str] = []
    current: list[str] = []
    quote: str | None = None
    index = 0
    length = len(command)
    while index < length:
        char = command[index]
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            index += 1
            continue
        if char in "'\"":
            quote = char
            current.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < length:
            current.append(char)
            current.append(command[index + 1])
            index += 2
            continue
        match = _CHAIN_SPLIT_RE.match(command, index)
        if match:
            segments.append("".join(current))
            current = []
            index = match.end()
            continue
        current.append(char)
        index += 1
    segments.append("".join(current))
    return [segment.strip() for segment in segments if segment.strip()]


def _starts_with_cd(segment: str) -> bool:
    """True when the segment's first token is ``cd``."""
    try:
        tokens = shlex.split(segment, posix=False)
    except ValueError:
        tokens = segment.split()
    return bool(tokens) and tokens[0] == "cd"


def _strip_cd(segment: str) -> str:
    """Return the segment with a leading ``cd [path]`` removed.

    ``run_command`` already pins the working directory, so a ``cd``
    carries no semantic weight. Returns an empty string when the
    segment is just the ``cd`` (nothing left to classify). Callers
    must check :func:`_starts_with_cd` first.
    """
    remainder = segment.lstrip()[len("cd"):].strip()
    return remainder


def _segment_intent(segment: str) -> tuple[str, str] | None:
    """Classify one chain segment into ``(kind, target)``, or None.

    Returns None when the segment has no classifiable target (the
    caller decides how to fall back).
    """
    try:
        tokens = shlex.split(segment, posix=False)
    except ValueError:
        tokens = segment.split()
    kind, target = _classify_shell(tokens)
    if not target:
        target = _redirect_target(tokens)
    if not target:
        return None
    return kind, target


def shell_intent(command: str) -> str:
    """Parse a shell command into ``<kind>:<target>``.

    Chained commands (``&&``, ``||``, ``;`` outside quotes) are split
    into segments; each is classified and the signatures are sorted and
    joined with ``+`` so chain order does not affect the key. A leading
    ``cd <path>`` segment is stripped first. When no segment yields a
    real target (everything is unparseable), the key falls back to the
    normalised prefix of the whole command, as before.
    """
    command = command.strip()
    segments = _split_chain(command)
    if not segments:
        return f"other:{_normalise_prefix(command)}"
    # Drop leading `cd <path>` segments: the tool pins cwd anyway.
    while len(segments) > 1 and _starts_with_cd(segments[0]):
        segments = segments[1:]
    classified = [pair for pair in
                  (result for result in (_segment_intent(s) for s in segments)
                   if result is not None)]
    if not classified:
        # Nothing classifiable: keep the old whole-command prefix key.
        return f"other:{_normalise_prefix(command)}"
    signatures = [f"{kind}:{target}" for kind, target in classified]
    if len(signatures) == 1:
        return signatures[0]
    return "+".join(sorted(signatures))


def _norm_path(path: str) -> str:
    return path.strip().replace("\\", "/")


def _normalise_prefix(command: str) -> str:
    """First few words of the command, for unparseable commands."""
    words = command.split()
    prefix = " ".join(words[:3])
    return prefix or command
