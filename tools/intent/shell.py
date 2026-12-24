"""Shell command parsing and classification for intent signatures."""

from __future__ import annotations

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

    # Strip leading sudo/env wrappers. The emptiness guard matters:
    # a segment that IS (or reduces to) `env`/`sudo` must fall through
    # to the `program = tokens[0]` line below only when tokens remain.
    while tokens and tokens[0] in {"sudo", "env"}:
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
        script = " ".join(rest[1:])
        match = re.search(r"[\w./\\-]+\.[A-Za-z][\w]*", script)
        if match:
            return "read", match.group(0).replace("\\", "/")
        # No file path in the inline script: key on the program alone
        # (``read:python``) so slices of inline scripts collapse.
        return "read", program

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
        if not target:
            # No path argument: the first non-flag argument is the
            # search pattern (``grep hello``) — key on it so that
            # ``grep hello`` and ``grep world`` differ.
            target = next(
                (t.strip("\"'") for t in rest if not t.startswith("-")),
                program,
            )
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


def _normalise_prefix(command: str) -> str:
    """First few words of the command, for unparseable commands."""
    words = command.split()
    prefix = " ".join(words[:3])
    return prefix or command


def _ts_intent(command: str, shell_kind: str) -> str | None:
    """Tree-sitter intent key for posix/powershell, or None to fall back.

    Returns ``None`` when the grammar package is unavailable (the
    caller falls back to the text-based parser). Returns the prefix
    key when the parse produces ERROR/MISSING nodes.
    """
    try:
        from tools.intent.shell_parser import (
            parse_shell_command,
            segments_from_tree,
        )
        parsed = parse_shell_command(command, shell_kind)
    except ImportError:
        return None
    if parsed is None:
        return None
    segments = segments_from_tree(parsed[1], shell_kind)
    if segments is None:
        # Unparseable command: prefix key, not a crash.
        return f"other:{_normalise_prefix(command)}"
    return _segments_key(command, segments)


def _segments_key(command: str,
                  segments: list[tuple[list[str], str]]) -> str:
    """Build the ``<kind>:<target>`` key from CST segments.

    Each segment is ``(tokens, redirect_target)``. A leading ``cd``
    segment is dropped (the tool pins cwd anyway). Redirection targets
    classify as ``append``. Signatures are sorted and joined with ``+``
    so segment order does not affect the key. When nothing is
    classifiable, the key falls back to the normalised prefix.
    """
    if len(segments) > 1:
        while segments and segments[0][0][:1] == ["cd"]:
            segments = segments[1:]
    classified: list[tuple[str, str]] = []
    for tokens, redirect in segments:
        if not tokens:
            continue
        if tokens[0] == "cd":
            continue
        kind, target = _classify_shell(tokens)
        if redirect:
            kind, target = "append", redirect
        if not target:
            continue
        classified.append((kind, target))
    if not classified:
        return f"other:{_normalise_prefix(command)}"
    signatures = [f"{kind}:{target}" for kind, target in classified]
    if len(signatures) == 1:
        return signatures[0]
    return "+".join(sorted(signatures))


def shell_intent(command: str, shell_kind: str = "cmd") -> str:
    """Parse a shell command into ``<kind>:<target>``.

    ``shell_kind`` selects the parser: ``posix``/``powershell`` use the
    Tree-sitter grammars (via ``tools.intent.shell_parser``) and key on
    ALL pipeline and chain segments; ``cmd`` uses the text-based parser
    below. Chained commands (``&&``, ``||``, ``;`` outside quotes) are
    split into segments; each is classified and the signatures are
    sorted and joined with ``+`` so chain order does not affect the key.
    A leading ``cd <path>`` segment is stripped first. When no segment
    yields a real target (everything is unparseable), the key falls back
    to the normalised prefix of the whole command, as before.
    """
    command = command.strip()
    if shell_kind in {"posix", "powershell"}:
        ts_key = _ts_intent(command, shell_kind)
        if ts_key is not None:
            return ts_key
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
