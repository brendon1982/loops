#!/usr/bin/env python3
"""Loop settings storage and validation for RalphMan.

Settings live in ``ralphman/data/settings.json`` and are the single source of
truth for the flags the feeder passes to ``ralph.cmd``. The defaults match
the values ``ralph.cmd`` used to hard-code, so behaviour is unchanged when
no settings file exists.

Changes made while a loop is running apply to the *next* loop: the feeder
re-reads this file before every loop it starts.

Channel ownership (one source of truth per value):

* This module owns the **feeder path** (``ralph_feeder.py`` -> ``ralph.cmd``)
  and the **RalphMan UI**; :func:`build_ralph_args` turns the settings file
  into the CLI flags defined in ``ralph/cli.py``.
* ``ralphman/loop/settings.py`` (``Settings``) owns the **engine path**
  (RalphMan board/scheduler); ``ralphman/server.py::_build_loop_settings``
  maps this module's keys onto the dataclass.
* ``ralph/cli.py`` owns the **standalone path** (flags + ``RALPH_*`` env
  vars).

Every key here must have a matching field in ``ralphman/loop/settings.py`` and a
matching CLI flag/env var in ``ralph/cli.py``;
``ralphman/tests/test_settings_parity.py::ChannelParityTest`` fails loudly when a
key is missing from any channel.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from urllib.parse import urlparse

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")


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
    # (the ``context_usage`` event, goal 48).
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
    # search_file behaviour (goal 54). ``searchSkipDirs`` lists directory
    # names skipped during workspace-wide recursion (the module constant
    # SKIP_DIRS in tools/search_file.py plus ``.ralph``, which caused the
    # original context blowup). The other three replace the module
    # constants DEFAULT_CONTEXT_LINES / DEFAULT_MAX_MATCHES /
    # MAX_LINE_CHARS; the model's per-call arguments still win.
    "searchSkipDirs": [".git", "__pycache__", "node_modules", ".ralph"],
    "searchContextLines": 5,
    "searchMaxMatches": 20,
    "searchLineMaxChars": 500,
    # Character cap for the progress record in the loop's system prompt
    # (v2 loop engine only: ``ProgressStore.read_for_prompt`` head+tail
    # cuts the record to this limit; the v1 loop reads PROGRESS.md and
    # has no counterpart — see ChannelParityTest in
    # ralphman/tests/test_settings_parity.py).
    "progressPromptLimit": 20000,
    # Prompt-file injection (goal 11): workspace-relative files whose
    # contents are injected into the loop/chat prompts as guidance
    # sections (``shared/prompt_files.py``; wiring is goal 12).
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
    # and ``systemPrompt``, an optional ``model``, and optional
    # ``maxIterations``/``maxSteps`` caps. ``maxPipelineRounds`` bounds
    # how many times the whole pipeline may run per review.
    "reviewPipeline": [
        {
            "name": "architecture",
            "systemPrompt": (
                "You are an architecture reviewer. Check the change "
                "against the project's structure and boundaries: module "
                "ownership, layering, and public interfaces. Report "
                "concrete problems with file references; do not restate "
                "what the change does."
            ),
            "model": "",
            "maxIterations": 20,
            "maxSteps": 50,
        },
        {
            "name": "code",
            "systemPrompt": (
                "You are a code reviewer. Check the change for bugs, "
                "missing tests, and rule violations (never claim work "
                "you did not run, keep changes inside the workspace). "
                "Report concrete problems with file references."
            ),
            "model": "",
            "maxIterations": 20,
            "maxSteps": 50,
        },
    ],
    "maxPipelineRounds": 5,
    "interval": 1,
    "verbose": True,
    "chatSystemPrompt": (
        "You are a helpful assistant in the RalphMan chat. You have tools "
        "for running commands, reading and editing files, searching files "
        "for patterns, managing the shared task board, and inspecting loop "
        "runs. Use them when they help answer the user. For locating code, "
        "prefer the file-search tool with context lines instead of grep/sed "
        "chains; after 2-3 searches for the same concept, stop searching and "
        "read the likely region directly. The current chat's title is "
        "provided in the system context; use the chat_rename tool to "
        "rename it when the user asks."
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
        "You have five tools:\n"
        "- `run_command`: run one non-interactive shell command in the "
        "workspace.\n"
        "- `read_file`: read a file, optionally by line range, with a byte "
        "cap.\n"
        "- `write_file`: create or append to a file in one call.\n"
        "- `edit_file`: apply exact-match find/replace hunks to a file.\n"
        "- `search_file`: find a pattern in a file or directory, with "
        "context lines.\n"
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

#: The verbatim pre-goal-18 ``loopPrompt`` default. A board ``loop_config``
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

# Validation rules mirror ralph.py's parse_args().
_INT_FIELDS = ("maxIterations", "maxSteps", "progressSteps", "maxOutput",
               "maxTokens", "contextWindow", "maxWriteSize", "maxEditHunks",
               "chatDuplicateStopAt", "boardQueryLimit", "boardSearchLimit",
               "progressPromptLimit", "searchContextLines", "searchMaxMatches",
               "searchLineMaxChars", "compactAtPercent", "promptFileLimit")
_FLOAT_FIELDS = ("commandTimeout", "interval", "pollInterval",
                 "killGraceTimeout", "taskkillTimeout")

#: Optional per-step integer caps in a review pipeline step.
_PIPELINE_STEP_INT_FIELDS = ("maxIterations", "maxSteps")


def _validate_pipeline_step(step, index):
    """Validate and normalise one review pipeline step.

    Returns a clean dict with only the known keys. Raises ValueError
    with a step-indexed message on any problem.
    """
    where = "Review pipeline step %d" % index
    if not isinstance(step, dict):
        raise ValueError("%s must be an object." % where)
    name = step.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("%s must have a non-empty name." % where)
    system_prompt = step.get("systemPrompt")
    if not isinstance(system_prompt, str) or not system_prompt.strip():
        raise ValueError("%s '%s' must have a non-empty systemPrompt."
                         % (where, name.strip()))
    model = step.get("model", "")
    if not isinstance(model, str):
        raise ValueError("%s '%s': model must be a string." % (where, name.strip()))
    clean = {
        "name": name.strip(),
        "systemPrompt": system_prompt.strip(),
        "model": model.strip(),
    }
    for field in _PIPELINE_STEP_INT_FIELDS:
        if field not in step:
            continue
        value = step[field]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("%s '%s': %s must be an integer."
                             % (where, name.strip(), field))
        if value < 1:
            raise ValueError("%s '%s': %s must be at least 1."
                             % (where, name.strip(), field))
        clean[field] = value
    return clean


def validate_review_pipeline(pipeline):
    """Validate a review pipeline (list of step dicts).

    Returns a new list of normalised steps; raises ValueError on any
    malformed step. An empty list is allowed (no review steps).
    """
    if not isinstance(pipeline, list):
        raise ValueError("Review pipeline must be a list of steps.")
    return [_validate_pipeline_step(step, i)
            for i, step in enumerate(pipeline)]


def resolve_review_pipeline(settings, feature=None):
    """Resolve the review pipeline for a feature.

    Layered resolution (intended design, only the global layer exists
    today):

    1. **Global** — ``settings["reviewPipeline"]`` from the settings
       file (this function's only implemented layer).
    2. **Workspace** — a workspace-level override (e.g. a
       ``reviewPipeline`` key in the workspace's board DB or a
       workspace settings file) that replaces the global pipeline.
       Not implemented yet.
    3. **Per-feature** — a feature-level override stored with the
       feature record that replaces the workspace/global pipeline.
       Not implemented yet; ``feature`` is accepted now so callers can
       pass it without changing signature later.

    Callers must always go through this function (never read
    ``settings["reviewPipeline"]`` directly) so adding the workspace
    and per-feature layers does not change any call site.
    """
    # Global layer only; workspace/per-feature layers are future work.
    return validate_review_pipeline(settings.get("reviewPipeline", []))


def default_settings() -> dict:
    """Return a deep copy of the built-in default settings.

    The copy is deep so callers can freely mutate nested structures
    (e.g. ``reviewPipeline`` step dicts) without corrupting DEFAULTS.
    """
    return copy.deepcopy(DEFAULTS)


def validate_settings(data) -> dict:
    """Validate a settings dict. Returns a clean dict or raises ValueError.

    Unknown keys are ignored; missing keys fall back to the defaults.
    """
    if not isinstance(data, dict):
        raise ValueError("Settings must be a JSON object.")
    result = default_settings()

    model = data.get("model", result["model"])
    if not isinstance(model, str):
        raise ValueError("Model must be a string.")
    result["model"] = model.strip()

    base_url = data.get("baseUrl", result["baseUrl"])
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("Base URL must be a non-empty string.")
    base_url = base_url.strip()
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Base URL must be an http(s) URL.")
    result["baseUrl"] = base_url

    for field in _INT_FIELDS:
        value = data.get(field, result[field])
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("%s must be an integer." % field)
        result[field] = value
    for field in _FLOAT_FIELDS:
        value = data.get(field, result[field])
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("%s must be a number." % field)
        result[field] = value
    verbose = data.get("verbose", result["verbose"])
    if not isinstance(verbose, bool):
        raise ValueError("Verbose must be true or false.")
    result["verbose"] = verbose

    chat_prompt = data.get("chatSystemPrompt", result["chatSystemPrompt"])
    if not isinstance(chat_prompt, str):
        raise ValueError("Chat system prompt must be a string.")
    result["chatSystemPrompt"] = chat_prompt.strip()

    pipeline = data.get("reviewPipeline", result["reviewPipeline"])
    result["reviewPipeline"] = validate_review_pipeline(pipeline)

    max_rounds = data.get("maxPipelineRounds", result["maxPipelineRounds"])
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
        raise ValueError("Max pipeline rounds must be an integer.")
    result["maxPipelineRounds"] = max_rounds

    skip_dirs = data.get("searchSkipDirs", result["searchSkipDirs"])
    if not isinstance(skip_dirs, list):
        raise ValueError("Search skip dirs must be a list of directory names.")
    clean_dirs = []
    for item in skip_dirs:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("Search skip dirs must be non-empty strings.")
        clean_dirs.append(item.strip())
    result["searchSkipDirs"] = clean_dirs

    prompt_files = data.get("promptFiles", result["promptFiles"])
    if not isinstance(prompt_files, list):
        raise ValueError("Prompt files must be a list of workspace-relative paths.")
    clean_prompt_files = []
    for item in prompt_files:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("Prompt files must be non-empty strings.")
        item = item.strip()
        if (os.path.isabs(item) or item.startswith("/") or item.startswith("\\")
                or ".." in item.replace("\\", "/").split("/")):
            raise ValueError("Prompt files must be workspace-relative paths "
                             "without '..' components.")
        clean_prompt_files.append(item)
    result["promptFiles"] = clean_prompt_files

    guidance_hint = data.get("projectGuidanceHint", result["projectGuidanceHint"])
    if not isinstance(guidance_hint, str):
        raise ValueError("Project guidance hint must be a string.")
    result["projectGuidanceHint"] = guidance_hint.strip()

    loop_prompt = data.get("loopPrompt", result["loopPrompt"])
    if not isinstance(loop_prompt, str):
        raise ValueError("Loop prompt must be a string.")
    loop_prompt = loop_prompt.strip()
    if not loop_prompt:
        raise ValueError("Loop prompt must not be empty.")
    if len(loop_prompt) > LOOP_PROMPT_MAX:
        raise ValueError("Loop prompt must be at most %d characters."
                         % LOOP_PROMPT_MAX)
    result["loopPrompt"] = loop_prompt

    # Range checks (same rules as ralph.py's parse_args()).
    if result["maxIterations"] < 1:
        raise ValueError("Max iterations must be at least 1.")
    if result["maxSteps"] < 1:
        raise ValueError("Max steps must be at least 1.")
    if result["progressSteps"] < 1:
        raise ValueError("Progress steps must be at least 1.")
    if result["commandTimeout"] <= 0:
        raise ValueError("Command timeout must be positive.")
    if result["maxOutput"] < 500:
        raise ValueError("Max output must be at least 500.")
    if result["maxTokens"] < 1:
        raise ValueError("Max tokens must be at least 1.")
    if result["contextWindow"] < 1:
        raise ValueError("Context window must be at least 1.")
    if result["pollInterval"] <= 0:
        raise ValueError("Poll interval must be positive.")
    if result["killGraceTimeout"] <= 0:
        raise ValueError("Kill grace timeout must be positive.")
    if result["taskkillTimeout"] <= 0:
        raise ValueError("Taskkill timeout must be positive.")
    if result["maxWriteSize"] < 1:
        raise ValueError("Max write size must be at least 1.")
    if result["maxEditHunks"] < 1:
        raise ValueError("Max edit hunks must be at least 1.")
    if result["progressPromptLimit"] < 1000:
        raise ValueError("Progress prompt limit must be at least 1000.")
    if result["promptFileLimit"] < 1000:
        raise ValueError("Prompt file limit must be at least 1000.")
    if result["interval"] < 0:
        raise ValueError("Interval must be at least 0.")
    if result["chatDuplicateStopAt"] < 1:
        raise ValueError("Chat duplicate stop threshold must be at least 1.")
    if result["compactAtPercent"] < 1 or result["compactAtPercent"] > 100:
        raise ValueError("Compact at percent must be between 1 and 100.")
    if result["boardQueryLimit"] < 1:
        raise ValueError("Board query limit must be at least 1.")
    if result["boardSearchLimit"] < 1:
        raise ValueError("Board search limit must be at least 1.")
    if result["maxPipelineRounds"] < 1:
        raise ValueError("Max pipeline rounds must be at least 1.")
    if result["searchContextLines"] < 0:
        raise ValueError("Search context lines must be at least 0.")
    if result["searchMaxMatches"] < 1:
        raise ValueError("Search max matches must be at least 1.")
    if result["searchLineMaxChars"] < 50:
        raise ValueError("Search line max chars must be at least 50.")
    return result


class SettingsStore:
    """Abstraction over settings persistence.

    The public surface (load/save/path) is the contract callers rely on;
    alternative backends can implement the same methods and be dropped in
    (duck-typed, mirroring :class:`chats.ChatStore`). The store owns the
    settings file path: pass ``path`` for an explicit file, or ``instance``
    to derive the instance-suffixed path via :func:`settings_path` (the
    single place instance-suffixed settings paths are built).
    """

    def __init__(self, path: str = None, instance=None):
        if path is not None:
            self.path = path
        else:
            self.path = settings_path(instance)

    def load(self) -> dict:
        """Load settings from disk, merged over the defaults.

        A missing or unreadable file yields the defaults; a corrupt file
        raises ValueError so the UI can surface it.
        """
        if not os.path.isfile(self.path):
            return default_settings()
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            raise ValueError("Could not read settings file: %s" % exc)
        return validate_settings(data)

    def save(self, data) -> dict:
        """Validate and atomically write settings. Returns the saved settings."""
        settings = validate_settings(data)
        directory = os.path.dirname(self.path)
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix="settings-", suffix=".tmp",
                                        dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(settings, fh, indent=2)
                fh.write("\n")
            os.replace(tmp_path, self.path)
        except OSError:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
        return settings


def build_ralph_args(settings: dict) -> list:
    """Build the CLI flag list for ralph.py from a settings dict.

    The flags are appended after ralph.cmd's own flags, and argparse takes
    the last occurrence of a repeated flag, so these override any defaults.
    """
    args = []
    if settings.get("model"):
        args.extend(["--model", str(settings["model"])])
    args.extend(["--base-url", str(settings["baseUrl"])])
    args.extend(["--max-iterations", str(int(settings["maxIterations"]))])
    args.extend(["--max-steps", str(int(settings["maxSteps"]))])
    args.extend(["--progress-steps", str(int(settings["progressSteps"]))])
    args.extend(["--command-timeout", str(settings["commandTimeout"])])
    args.extend(["--max-output", str(int(settings["maxOutput"]))])
    args.extend(["--max-tokens", str(int(settings["maxTokens"]))])
    args.extend(["--context-window", str(int(settings["contextWindow"]))])
    args.extend(["--poll-interval", str(settings["pollInterval"])])
    args.extend(["--kill-grace-timeout", str(settings["killGraceTimeout"])])
    args.extend(["--taskkill-timeout", str(settings["taskkillTimeout"])])
    args.extend(["--max-write-size", str(int(settings["maxWriteSize"]))])
    args.extend(["--max-edit-hunks", str(int(settings["maxEditHunks"]))])
    args.extend(["--search-skip-dirs",
                 ",".join(str(d) for d in settings["searchSkipDirs"])])
    args.extend(["--search-context-lines",
                 str(int(settings["searchContextLines"]))])
    args.extend(["--search-max-matches",
                 str(int(settings["searchMaxMatches"]))])
    args.extend(["--search-line-max-chars",
                 str(int(settings["searchLineMaxChars"]))])
    args.extend(["--interval", str(settings["interval"])])
    if settings.get("verbose"):
        args.append("--verbose")
    return args
