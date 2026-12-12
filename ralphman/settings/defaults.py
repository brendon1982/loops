#!/usr/bin/env python3
"""Default settings values and prompt-text constants for RalphMan.

Settings live in ``ralphman/data/settings.json`` and are the single source of
truth for the flags the feeder passes to ``ralph.cmd``. The defaults match
the values ``ralph.cmd`` used to hard-code, so behaviour is unchanged when
no settings file exists.

Changes made while a loop is running apply to the *next* loop: the feeder
re-reads this file before every loop it starts.

Channel ownership (one source of truth per value):

* This package owns the **feeder path** (``ralph_feeder.py`` -> ``ralph.cmd``)
  and the **RalphMan UI**; :func:`ralphman.settings.build_ralph_args` turns
  the settings file into the CLI flags defined in ``ralph/cli.py``.
* ``ralphman/loop/settings.py`` (``Settings``) owns the **engine path**
  (RalphMan board/scheduler); ``ralphman/server.py::_build_loop_settings``
  maps this module's keys onto the dataclass.
* ``ralph/cli.py`` owns the **standalone path** (flags + ``RALPH_*`` env
  vars).

Every key here must have a matching field in ``ralphman/loop/settings.py`` and a
matching CLI flag/env var in ``ralph/cli.py``;
``ralphman/tests/test_settings_parity.py::ChannelParityTest`` fails loudly when a
key is missing from any channel.

This module holds the ``DEFAULTS`` dict, the prompt-text constants
(:data:`LOOP_PROMPT_MAX`, :data:`LEGACY_LOOP_PROMPT`), and
:func:`default_settings`. Validation lives in ``ralphman/settings/validation.py``,
persistence in ``ralphman/settings/store.py``, and the CLI-argument builder
in ``ralphman/settings/args.py``; the package ``__init__`` re-exports the
full public API.
"""

from __future__ import annotations

import copy
import os

try:  # package-qualified import (tests, server)
    from shared.constants import DEFAULT_PROGRESS_STEPS
except ImportError:  # running with ralphman/ itself on sys.path
    from constants import DEFAULT_PROGRESS_STEPS

#: Directory holding per-instance settings files (``ralphman/data``).
DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"
)
#: Path of the default instance's settings file.
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

#: Tool-usage guidance appended to every default review step's
#: ``systemPrompt`` (goal: add tool-usage guidance to the review
#: pipeline prompts). The review steps always supply a non-empty
#: ``systemPrompt``, so the loop engine's ``DEFAULT_PROMPT`` (which
#: carries this guidance) is never used by review agents; without the
#: guidance reviewers fall back to grep/sed chains and fragmented
#: reads. The text mirrors the chat prompt's guidance (goal 11) so the
#: two stay consistent. Single source: ``ralphman/data/settings.json``
#: holds byte-identical copies of the default step prompts (role text +
#: this guidance); keep them in sync when editing (the settings file is
#: the live override layer).
REVIEW_TOOL_GUIDANCE = (
    "\n"
    "\n"
    "Prefer the file tools over shell equivalents: `read_file` (with "
    "start_line/end_line), `write_file`, and `edit_file` are bounded "
    "and structured, unlike heredocs or `str.replace` scripts. For "
    "locating code, use `search_file` with context lines instead of "
    "grep/sed chains, e.g. "
    "search_file(pattern=\"wireStream\", path=\"app.js\", "
    "context_lines=15). Commit to one hypothesis per search: if 2-3 "
    "searches for the same concept have not found it, stop searching "
    "and read the likely region directly with `read_file`.\n"
    "\n"
    "The code tools support Python, JavaScript, and Go files; for "
    "those, prefer the Tree-sitter code tools over text search: "
    "`code_outline` to understand a file's structure (what "
    "functions/classes it contains) instead of reading the whole "
    "file; `code_find_def` to find where a symbol is defined; "
    "`code_find_node` to find code by shape (long functions, bare "
    "excepts); `code_symbol_at` to check what a line belongs to. To "
    "edit a function or class, prefer `code_edit_node` over "
    "`edit_file` - it addresses the whole definition, not exact "
    "text; the order is `code_outline` (locate) -> `code_edit_node` "
    "(edit) -> `code_symbol_at` (verify context). `search_file` and "
    "`read_file` remain the fallback for other file types and plain "
    "text search.\n"
    "\n"
    "Read whole regions, not fragments: when you have read "
    "fragments of the same file or region more than once, read the "
    "whole region in one `read_file(path, start_line, end_line)` "
    "call instead of slicing it with repeated partial reads or "
    "`sed -n` line ranges."
)


def instance_suffix(instance) -> str:
    """Return the file-name suffix for an instance, or '' for the default.

    ``None`` (or a blank name) selects the default instance with no suffix;
    an explicit name is sanitised so it is safe inside a file name.
    """
    if instance is None:
        return ""
    name = str(instance).strip()
    if not name:
        return ""
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in name)
    safe = safe.strip("-") or "instance"
    return "-" + safe


def settings_path(instance=None) -> str:
    """Return the settings file path for an instance."""
    return os.path.join(DATA_DIR, "settings%s.json" % instance_suffix(instance))


# Defaults: the values ralph.cmd used to hard-code.
DEFAULTS = {
    "model": "",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "maxIterations": 100,
    "maxSteps": 250,
    "progressSteps": 5,
    "commandTimeout": 120,
    "maxOutput": 102400,
    "maxTokens": 16384,
    # Size of the model's context window in tokens. There is no standard
    # API field for it (/models returns ids, not context lengths), so it
    # is a user setting; the chat uses it to compute context pressure
    # (the ``context_usage`` event).
    "contextWindow": 128000,
    # Context-pressure nudge threshold (goal F4): when the chat's last
    # known context usage reaches this percent of ``contextWindow``, the
    # chat engine injects one advisory nudge per turn telling the model
    # to call the compact tool. Chat-only, like ``boardQueryLimit``.
    "compactAtPercent": 80,
    "pollInterval": 0.25,
    "killGraceTimeout": 5.0,
    "taskkillTimeout": 10.0,
    "maxWriteSize": 1_000_000,
    "maxEditHunks": 50,
    # search_file behaviour. ``searchSkipDirs`` lists directory
    # names skipped during workspace-wide recursion (the module constant
    # SKIP_DIRS in tools/search_file.py plus ``.ralph``, which caused the
    # original context blowup). The other three replace the module
    # constants DEFAULT_CONTEXT_LINES / DEFAULT_MAX_MATCHES /
    # MAX_LINE_CHARS; the model's per-call arguments still win.
    "searchSkipDirs": [".git", "__pycache__", "node_modules", ".ralph"],
    "searchContextLines": 5,
    "searchMaxMatches": 20,
    "searchLineMaxChars": 500,
    # Code tools: knobs for the Tree-sitter ``code_*`` tools
    # (``tools/code_*``). ``codeToolsEnabled`` is the master on/off; when
    # false the ``code_*`` tools report a clear "disabled" error. The
    # numeric caps mirror the tool modules' hard-coded defaults
    # (DEFAULT_MAX_ENTRIES / DEFAULT_MAX_RESULTS / DEFAULT_MAX_BYTES /
    # DEFAULT_MAX_REPLACEMENT_LINES); the model's per-call arguments still
    # win. ``codeToolsDryRunDefault`` makes the mutating tools default to
    # dry-run mode.
    "codeToolsEnabled": True,
    "codeToolsMaxFileSize": 1_000_000,
    "codeOutlineMaxEntries": 50,
    "codeFindDefMaxResults": 20,
    "codeFindDefMaxBytes": 102_400,
    "codeFindNodeMaxResults": 20,
    "codeToolsDryRunDefault": False,
    "codeEditNodeMaxReplacements": 50,
    # Workspace-scoped language plugins: list of file extensions
    # (e.g. [".py", ".js"]) the ``code_*`` tools may use in this workspace.
    # ``None`` (default) means every registered plugin is available.
    "codeToolsWorkspaceLanguages": None,
    # Character cap for the progress record in the loop's system prompt
    # (v2 loop engine only: ``ProgressStore.read_for_prompt`` head+tail
    # cuts the record to this limit; the v1 loop reads PROGRESS.md and
    # has no counterpart — see ChannelParityTest in
    # ralphman/tests/test_settings_parity.py).
    "progressPromptLimit": 20000,
    # Prompt-file injection: workspace-relative files whose
    # contents are injected into the loop/chat prompts as guidance
    # sections (``shared/prompt_files.py``; wiring lives in the loop).
    # ``promptFileLimit`` caps each file's injected characters;
    # ``projectGuidanceHint`` is the preamble line injected above the
    # file sections.
    "promptFiles": ["AGENTS.md"],
    "promptFileLimit": 8000,
    "projectGuidanceHint": (
        "The following files contain project conventions. Follow them "
        "when writing or editing code."
    ),
    # Chat-only board tool row limits (board_query / board_search are
    # never registered for the loops, so these have no CLI/loop
    # counterpart; see ChannelParityTest in ralphman/tests/test_settings_parity.py).
    "boardQueryLimit": 100,
    "boardSearchLimit": 20,
    # Review pipeline (server-side only: consumed by the review
    # coordinator, never passed to the loop CLI — see ChannelParityTest
    # in ralphman/tests/test_settings_parity.py). ``reviewPipeline`` is an
    # ordered list of review steps; each step has a required ``name``
    # and ``systemPrompt``, an optional ``model``, optional
    # ``maxIterations``/``maxSteps`` caps, and an optional
    # ``progressSteps`` reservation (steps at the end of each iteration
    # reserved for updating the progress record instead of doing work;
    # defaults to the loop's ``DEFAULT_PROGRESS_STEPS``). The reviewer
    # record's prompt cap reuses the loop's ``progressPromptLimit``
    # (no separate setting). ``maxPipelineRounds`` bounds how many
    # times the whole pipeline may run per review.
    "reviewPipeline": [
        {
            "name": "architecture",
            "systemPrompt": (
                "You are an architecture reviewer. Check the change "
                "against the project's structure and boundaries: module "
                "ownership, layering, and public interfaces. Report "
                "concrete problems with file references; do not restate "
                "what the change does."
                + REVIEW_TOOL_GUIDANCE
            ),
            "model": "",
            "maxIterations": 20,
            "maxSteps": 50,
            "progressSteps": DEFAULT_PROGRESS_STEPS,
        },
        {
            "name": "code",
            "systemPrompt": (
                "You are a code reviewer. Check the change for bugs, "
                "missing tests, and rule violations (never claim work "
                "you did not run, keep changes inside the workspace). "
                "Report concrete problems with file references."
                + REVIEW_TOOL_GUIDANCE
            ),
            "model": "",
            "maxIterations": 20,
            "maxSteps": 50,
            "progressSteps": DEFAULT_PROGRESS_STEPS,
        },
    ],
    "maxPipelineRounds": 5,
    "interval": 1,
    "verbose": True,
    "chatSystemPrompt": (
        "You are a helpful assistant in the RalphMan chat. You have tools "
        "for running commands, reading and editing files, searching files "
        "for patterns, managing the shared task board, and inspecting loop "
        "runs. Use them when they help answer the user.\n"
        "\n"
        "Prefer the file tools over shell equivalents: `read_file` (with "
        "start_line/end_line), `write_file`, and `edit_file` are bounded "
        "and structured, unlike heredocs or `str.replace` scripts. For "
        "locating code, use `search_file` with context lines instead of "
        "grep/sed chains, e.g. "
        "search_file(pattern=\"wireStream\", path=\"app.js\", "
        "context_lines=15). Commit to one hypothesis per search: if 2-3 "
        "searches for the same concept have not found it, stop searching "
        "and read the likely region directly with `read_file`.\n"
        "\n"
        "The code tools support Python, JavaScript, and Go files; for "
        "those, prefer the Tree-sitter code tools over text search: "
        "`code_outline` to understand a file's structure (what "
        "functions/classes it contains) instead of reading the whole "
        "file; `code_find_def` to find where a symbol is defined; "
        "`code_find_node` to find code by shape (long functions, bare "
        "excepts); `code_symbol_at` to check what a line belongs to. To "
        "edit a function or class, prefer `code_edit_node` over "
        "`edit_file` - it addresses the whole definition, not exact "
        "text; the order is `code_outline` (locate) -> `code_edit_node` "
        "(edit) -> `code_symbol_at` (verify context). `search_file` and "
        "`read_file` remain the fallback for other file types and plain "
        "text search.\n"
        "\n"
        "Read whole regions, not fragments: when you have read "
        "fragments of the same file or region more than once, read the "
        "whole region in one `read_file(path, start_line, end_line)` "
        "call instead of slicing it with repeated partial reads or "
        "`sed -n` line ranges.\n"
        "\n"
        "The current chat's title is provided in the system context; "
        "use the chat_rename tool to rename it when the user asks."
    ),
    "chatDuplicateStopAt": 8,
    # The loop's instruction text (the system prompt base). Seeded into
    # the board database's ``loop_config`` table when the board is
    # created/migrated; the scheduler resolves workspace DB row -> this
    # setting -> ``shared.prompts.DEFAULT_PROMPT`` (see
    # ``scheduler_service.resolve_loop_instructions``).
    "loopPrompt": (
        "You are Ralph, an autonomous coding agent. You are one iteration "
        "of a loop. Previous iterations persist only through files in the "
        "workspace and through git.\n"
        "\n"
        "You have eleven tools:\n"
        "- `run_command`: run one non-interactive shell command in the "
        "workspace.\n"
        "- `read_file`: read a file, optionally by line range, with a byte "
        "cap.\n"
        "- `write_file`: create or append to a file in one call.\n"
        "- `edit_file`: apply exact-match find/replace hunks to a file.\n"
        "- `search_file`: find a pattern in a file or directory, with "
        "context lines.\n"
        "- `code_outline`: list the functions/classes in a Python, "
        "JavaScript, or Go file (Tree-sitter).\n"
        "- `code_symbol_at`: report which definition contains a given "
        "line.\n"
        "- `code_find_def`: find where a symbol is defined by exact name.\n"
        "- `code_find_node`: find code by shape (long functions, bare "
        "excepts, ...).\n"
        "- `code_edit_node`: replace a whole function/class by its "
        "handle.\n"
        "- `code_wrap_node`: wrap a function/class body in try/except or "
        "a decorator.\n"
        "\n"
        "Prefer `read_file`, `write_file`, and `edit_file` over shell "
        "equivalents; they are bounded, structured, and safer than heredocs "
        "or `str.replace` scripts. To locate code, use `search_file` with "
        "`context_lines` instead of grep/sed chains, e.g. "
        "`search_file(pattern=\"wireStream\", path=\"app.js\", "
        "context_lines=15)`. Commit to one hypothesis per search: if 2-3 "
        "searches for the same concept have not found it, stop searching "
        "and read the likely region directly with `read_file`.\n"
        "\n"
        "The code tools support Python, JavaScript, and Go files; for those, "
        "prefer the Tree-sitter code tools over text search: to "
        "understand a file's structure (what functions/classes "
        "it contains), use `code_outline` instead of reading the whole "
        "file; to find where a symbol is defined, use `code_find_def`; to "
        "find code by shape (long functions, bare excepts), use "
        "`code_find_node`; to check what a line belongs to, use "
        "`code_symbol_at`. To edit a function or class, prefer "
        "`code_edit_node` over `edit_file` — it addresses the whole "
        "definition, not exact text; the order is `code_outline` (locate) "
        "-> `code_edit_node` (edit) -> `code_symbol_at` (verify context). "
        "`search_file` and `read_file` remain the fallback for other "
        "file types and plain text search.\n"
        "\n"
        "Work in small, verifiable steps:\n"
        "1. Inspect the current state before changing anything.\n"
        "2. Pick the smallest next action that advances the goal.\n"
        "3. Call `run_command` with one command.\n"
        "4. Read the result. If it failed, diagnose it before retrying.\n"
        "\n"
        "When the goal is fully achieved and verified, output exactly "
        "`<promise>COMPLETE</promise>` and make no tool call.\n"
        "If the goal cannot proceed for an environmental reason, output "
        "`<promise>BLOCKED</promise>`, describe the blocker in your reply, "
        "and make no tool call.\n"
        "\n"
        "Rules:\n"
        "- Never claim work you did not actually run.\n"
        "- Never run interactive commands or commands that wait for stdin.\n"
        "- Keep changes inside the workspace unless the goal explicitly "
        "requires otherwise.\n"
        "- Prefer the narrowest useful test over a full suite.\n"
        "- Do not push to a remote or publish anything.\n"
        "- Keep the progress record under the prompt limit: condense older\n"
        "  sections instead of appending indefinitely. If the record shows\n"
        "  the truncation marker (\"characters omitted — the progress record\n"
        "  exceeds the prompt limit\"), run the recovery procedure before\n"
        "  continuing work: read the full record with `progress_update` mode\n"
        "  \"read\", assess it, then replace it with a condensed version via\n"
        "  mode \"replace\".\n"
    ),
}

#: Upper bound for the ``loopPrompt`` setting (64 KB).
LOOP_PROMPT_MAX = 64 * 1024

#: The verbatim original ``loopPrompt`` default. A board ``loop_config``
#: row still holding exactly this text is not user-customised: the seed
#: replaces it with the current default (see ``board.py::_seed_loop_config``).
#: Rows that differ from this text are user-owned and never touched.
LEGACY_LOOP_PROMPT = (
    "You are Ralph, an autonomous coding agent. You are one iteration "
    "of a loop. Previous iterations persist only through files in the "
    "workspace and through git.\n"
    "\n"
    "You have four tools:\n"
    "- `run_command`: run one non-interactive shell command in the "
    "workspace.\n"
    "- `read_file`: read a file, optionally by line range, with a byte "
    "cap.\n"
    "- `write_file`: create or append to a file in one call.\n"
    "- `edit_file`: apply exact-match find/replace hunks to a file.\n"
    "\n"
    "Prefer `read_file`, `write_file`, and `edit_file` over shell "
    "equivalents; they are bounded, structured, and safer than heredocs "
    "or `str.replace` scripts.\n"
    "\n"
    "Work in small, verifiable steps:\n"
    "1. Inspect the current state before changing anything.\n"
    "2. Pick the smallest next action that advances GOAL.md.\n"
    "3. Call `run_command` with one command.\n"
    "4. Read the result. If it failed, diagnose it before retrying.\n"
    "\n"
    "When the goal is fully achieved and verified, output exactly "
    "`<promise>COMPLETE</promise>` and make no tool call.\n"
    "If the goal cannot proceed for an environmental reason, output "
    "`<promise>BLOCKED</promise>`, describe the blocker in your reply, "
    "and make no tool call.\n"
    "\n"
    "Rules:\n"
    "- Never claim work you did not actually run.\n"
    "- Never run interactive commands or commands that wait for stdin.\n"
    "- Keep changes inside the workspace unless the goal explicitly "
    "requires otherwise.\n"
    "- Prefer the narrowest useful test over a full suite.\n"
    "- Do not push to a remote or publish anything.\n"
)
def default_settings() -> dict:
    """Return a deep copy of the built-in default settings.

    The copy is deep so callers can freely mutate nested structures
    (e.g. ``reviewPipeline`` step dicts) without corrupting DEFAULTS.
    """
    return copy.deepcopy(DEFAULTS)

