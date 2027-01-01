"""Loop settings for the v2 loop engine.

A plain dataclass holding the loop configuration knobs, so the
scheduler can construct one per card without argparse.

The values are read from ``ralphman/data/settings*.json`` (via the
``ralphman.settings`` package) and passed straight into :class:`Settings`.

Every knob here must have a matching key in the ``ralphman.settings``
package (DEFAULTS + validation); ``ChannelParityTest`` fails loudly when a
key is missing.
"""

from __future__ import annotations

from dataclasses import dataclass

from ralphman.shared.constants import DEFAULT_BASE_URL, DEFAULT_PROGRESS_STEPS
from tools.chat_support.compact import MAX_SUMMARY_CHARS
from tools.file_tools.edit_file import DEFAULT_MAX_HUNKS
from tools.file_tools.search_file import (
    DEFAULT_CONTEXT_LINES,
    DEFAULT_MAX_MATCHES,
    MAX_LINE_CHARS,
    SKIP_DIRS,
)
from tools.file_tools.read_image import DEFAULT_MAX_IMAGE_SIZE
from tools.file_tools.run_command import (
    DEFAULT_KILL_GRACE_TIMEOUT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_TASKKILL_TIMEOUT,
)
from tools.file_tools.write_file import DEFAULT_MAX_WRITE_SIZE


@dataclass
class Settings:
    """Configuration for one :func:`ralphman.loop.engine.run_loop` run."""

    base_url: str = DEFAULT_BASE_URL
    api_key: str = ""
    model: str = ""
    #: API dialect selector (``provider`` setting): ``"openai-compatible"``
    #: routes to ``shared.api_client``, ``"anthropic"`` to
    #: ``shared.anthropic_client``, ``"openai-responses"`` to
    #: ``shared.responses_client`` — all via ``shared.api_router``.
    provider: str = "openai-compatible"
    #: The user-configured Anthropic thinking budget map
    #: (``{"low", "medium", "high"}`` -> ``budget_tokens``), resolved
    #: from the ``anthropicThinkingBudget*`` settings keys by
    #: :func:`shared.reasoning.default_anthropic_budgets`. ``None``
    #: (the production default when no resolver ran) keeps the
    #: Anthropic client's module defaults.
    anthropic_thinking_budgets: dict | None = None
    #: The loop's thinking level (``loopThinkingLevel``): one of
    #: :data:`shared.reasoning.REASONING_EFFORTS`, already converted
    #: from the stored setting (``"auto"`` -> ``None``) by
    #: :func:`shared.reasoning.resolve_effort` at the builder.
    #: ``None`` (unset) omits every reasoning field from the wire.
    thinking_level: str | None = None
    max_iterations: int = 10
    max_steps: int = 25
    progress_steps: int = DEFAULT_PROGRESS_STEPS
    command_timeout: float = 120.0
    #: Char cap on ``run_command`` output. Post-chain this is ONLY the
    #: run_command path's budget: it feeds ``run_command``'s own in-tool
    #: hedge cut, and the chain builder maps it onto the ceiling's
    #: ``run_command`` per-tool override (the marker names this key).
    #: The cross-tool result ceiling is ``tool_policy``'s job now.
    max_output: int = 8000
    max_tokens: int = 16384
    #: Size of the model's context window in tokens. There is no standard
    #: API field for it (/models returns ids, not context lengths), so it
    #: is a user setting; the chat uses it to compute context pressure
    #: (the ``context_usage`` event).
    context_window: int = 128000
    #: Character cap for the compact tool's summary
    #: (``compactSummaryMaxChars``). The loop's compact branch
    #: enforces it and the per-turn compact spec description shows it.
    compact_summary_max_chars: int = MAX_SUMMARY_CHARS
    #: How many times a truncated XML tool call may be retried within
    #: one iteration before the iteration ends with ``no_action``.
    max_truncated_tool_call_retries: int = 2
    #: How many times a turn truncated at the token cap
    #: (``finish_reason == "length"`` with no tool calls) may be
    #: retried within one iteration before the iteration ends with
    #: ``no_action``.
    max_length_truncated_retries: int = 2
    interval: float = 0.0
    #: Seconds between polls of an in-flight ``run_command`` subprocess.
    poll_interval: float = DEFAULT_POLL_INTERVAL
    #: Seconds to wait for the process tree to exit after a kill.
    kill_grace_timeout: float = DEFAULT_KILL_GRACE_TIMEOUT
    #: Timeout for the ``taskkill`` call itself (Windows only).
    taskkill_timeout: float = DEFAULT_TASKKILL_TIMEOUT
    #: Maximum bytes of content in a single ``write_file`` call.
    max_write_size: int = DEFAULT_MAX_WRITE_SIZE
    #: Maximum number of hunks in a single ``edit_file`` call.
    max_edit_hunks: int = DEFAULT_MAX_HUNKS
    #: Maximum size (bytes) of one image returned by ``read_image``
    #: (``readImageMaxSizeMB``).
    read_image_max_size: int = DEFAULT_MAX_IMAGE_SIZE
    #: Directory names skipped during ``search_file`` recursion
    #: (``searchSkipDirs``).
    search_skip_dirs: list[str] | None = None
    #: Default context lines for ``search_file`` matches
    #: (``searchContextLines``); the model's per-call argument wins.
    search_context_lines: int = DEFAULT_CONTEXT_LINES
    #: Default max matches for ``search_file`` (``searchMaxMatches``);
    #: the model's per-call argument wins.
    search_max_matches: int = DEFAULT_MAX_MATCHES
    #: Per-line truncation threshold for ``search_file`` output
    #: (``searchLineMaxChars``).
    search_line_max_chars: int = MAX_LINE_CHARS
    #: Byte size above which ``code_*`` tools skip parsing a file
    #: (``codeToolsMaxFileSize``).
    code_tools_max_file_size: int = 1_000_000
    #: Cap on definitions returned by ``code_outline``
    #: (``codeOutlineMaxEntries``).
    code_outline_max_entries: int = 50
    #: Cap on matches returned by ``code_search_def``
    #: (``codeSearchDefMaxResults``).
    code_search_def_max_results: int = 20
    #: Output byte budget for ``code_search_def`` (``codeSearchDefMaxBytes``).
    code_search_def_max_bytes: int = 102_400
    #: Cap on matches returned by ``code_search_node``
    #: (``codeSearchNodeMaxResults``).
    code_search_node_max_results: int = 20
    #: Cap on lines in ``new_text`` for ``code_edit_node``
    #: (``codeEditNodeMaxReplacements``).
    code_edit_node_max_replacements: int = 50
    #: Extensions the ``code_*`` tools may parse in this workspace
    #: (``codeToolsWorkspaceLanguages``). ``None`` means every
    #: registered language plugin is available.
    code_workspace_languages: list | None = None
    #: The raw ``toolPolicy`` settings value (the composable
    #: tool-policy block, ``tools/core/tool_policy.py``). ``None``
    #: keeps the chain builder's defaults (cross-tool ceiling
    #: ``None`` — uncapped — until the scheduler projects the block
    #: in). The chain builder is tolerant of malformed values, so the
    #: stored value is passed through without cleaning here.
    tool_policy: dict | None = None
    #: Character cap for the progress record in the system prompt
    #: (``progressPromptLimit``). ``ProgressStore.read_for_prompt``
    #: replaces an over-limit record with a condensation instruction.
    progress_limit: int = 20000
    #: Workspace-relative prompt files injected into the prompt as
    #: guidance sections (``promptFiles``; ``shared/prompt_files.py``).
    prompt_files: list[str] | None = None
    #: Character cap per injected prompt file (``promptFileLimit``).
    prompt_file_limit: int = 8000
    #: Preamble line injected above the prompt-file sections
    #: (``projectGuidanceHint``).
    project_guidance_hint: str = (
        "The following files contain project conventions. Follow them "
        "when writing or editing code."
    )
    #: Kanban board database the board tools operate on. ``None`` means
    #: the board tools resolve their default under the workspace
    #: directory (``<workspace>/ralphman/data/board.db``); the scheduler passes the
    #: configured value from ``ralphman/paths.py``.
    board_path: str | None = None
    #: The raw ``skills`` settings value (the per-consumer enable maps,
    #: ``shared/skills.py``). The loop reads it through its own ``loop``
    #: consumer map; ``None`` keeps the resolver's defaults. The resolver
    #: is tolerant of malformed values, so the scheduler passes the
    #: stored value through without cleaning here.
    skills: dict | None = None
    #: Workspace-relative folder holding workspace skills (the
    #: ``skillsDir`` key). ``None`` falls back to the resolver's default
    #: (``shared.skills.WORKSPACE_DIR_NAME``).
    skills_dir: str | None = None

    def __post_init__(self):
        if self.search_skip_dirs is None:
            self.search_skip_dirs = sorted(SKIP_DIRS)
        if self.prompt_files is None:
            self.prompt_files = ["AGENTS.md"]
