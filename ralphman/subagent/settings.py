"""Settings for the subagent runner.

A plain dataclass (the ``ralphman.loop.settings`` pattern) so a worker
can construct one per run without argparse. Only the knobs the
subagent run actually reads live here — no board furniture (no
PROGRESS.md knobs, no board paths): the runner is a scoped worker, not
a board loop.
"""

from __future__ import annotations

from dataclasses import dataclass

from shared.constants import (
    DEFAULT_BASE_URL,
    DUPLICATE_BLOCK_AT,
    DUPLICATE_STOP_AT,
    DUPLICATE_WARN_AT,
)
from shared.context_pressure import COMPACT_AT_PERCENT_DEFAULT
from tools.edit_file import DEFAULT_MAX_HUNKS
from tools.read_image import DEFAULT_MAX_IMAGE_SIZE
from tools.run_command import (
    DEFAULT_KILL_GRACE_TIMEOUT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_TASKKILL_TIMEOUT,
)
from tools.search_file import (
    DEFAULT_CONTEXT_LINES,
    DEFAULT_MAX_MATCHES,
    MAX_LINE_CHARS,
    SKIP_DIRS,
)
from tools.write_file import DEFAULT_MAX_WRITE_SIZE


@dataclass
class SubagentSettings:
    """Configuration for one :func:`ralphman.subagent.runner.run_subagent`."""

    base_url: str = DEFAULT_BASE_URL
    api_key: str = ""
    model: str = ""
    provider: str = "openai-compatible"
    max_tokens: int = 16384
    #: Deliberately very high: the users manage run duration via cancel,
    #: so there is no advertised iteration cap. The guard exists only
    #: as a pathological-loop backstop and may be configured later —
    #: keep it out of user-facing surfaces.
    max_iterations: int = 100_000
    command_timeout: float = 120.0
    max_output: int = 8000
    duplicate_detection_enabled: bool = True
    duplicate_warn_at: int = DUPLICATE_WARN_AT
    duplicate_block_at: int = DUPLICATE_BLOCK_AT
    duplicate_stop_at: int = DUPLICATE_STOP_AT
    poll_interval: float = DEFAULT_POLL_INTERVAL
    kill_grace_timeout: float = DEFAULT_KILL_GRACE_TIMEOUT
    taskkill_timeout: float = DEFAULT_TASKKILL_TIMEOUT
    max_write_size: int = DEFAULT_MAX_WRITE_SIZE
    max_edit_hunks: int = DEFAULT_MAX_HUNKS
    read_image_max_size: int = DEFAULT_MAX_IMAGE_SIZE
    search_skip_dirs: list[str] | None = None
    search_context_lines: int = DEFAULT_CONTEXT_LINES
    search_max_matches: int = DEFAULT_MAX_MATCHES
    search_line_max_chars: int = MAX_LINE_CHARS
    code_tools_enabled: bool = True
    code_tools_max_file_size: int = 1_000_000
    code_outline_max_entries: int = 50
    code_search_def_max_results: int = 20
    code_search_def_max_bytes: int = 102_400
    code_search_node_max_results: int = 20
    code_edit_node_max_replacements: int = 50
    code_tools_dry_run_default: bool = False
    code_workspace_languages: list | None = None
    #: Workspace-relative prompt files injected into the system prompt
    #: as guidance sections (the loop's ``promptFiles`` pattern).
    prompt_files: list[str] | None = None
    prompt_file_limit: int = 8000
    project_guidance_hint: str = (
        "The following files contain project conventions. Follow them "
        "when writing or editing code."
    )
    #: Character cap for the compact tool's summary.
    compact_summary_max_chars: int = 8000
    #: Size of the model's context window in tokens (the loop's
    #: ``Settings.context_window`` default): the runner computes
    #: context pressure from it for the nudge check.
    context_window: int = 128000
    #: Context-pressure threshold: when the run's last known usage
    #: reaches this percent of ``context_window``, the runner nudges
    #: the model to call ``compact`` (default from
    #: ``shared.context_pressure``).
    compact_at_percent: int = COMPACT_AT_PERCENT_DEFAULT

    def __post_init__(self):
        if self.search_skip_dirs is None:
            self.search_skip_dirs = sorted(SKIP_DIRS)
        if self.prompt_files is None:
            self.prompt_files = ["AGENTS.md"]
