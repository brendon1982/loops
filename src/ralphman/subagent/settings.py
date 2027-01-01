"""Settings for the subagent runner.

A plain dataclass (the ``ralphman.loop.settings`` pattern) so a worker
can construct one per run without argparse. Only the knobs the
subagent run actually reads live here — no board furniture (no
PROGRESS.md knobs, no board paths): the runner is a scoped worker, not
a board loop.
"""

from __future__ import annotations

from dataclasses import dataclass

from ralphman.shared.constants import DEFAULT_BASE_URL
from ralphman.shared.reasoning import default_anthropic_budgets, resolve_effort
from tools.file_tools.edit_file import DEFAULT_MAX_HUNKS
from tools.file_tools.read_image import DEFAULT_MAX_IMAGE_SIZE
from tools.file_tools.run_command import (
    DEFAULT_KILL_GRACE_TIMEOUT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_TASKKILL_TIMEOUT,
)
from tools.file_tools.search_file import (
    DEFAULT_CONTEXT_LINES,
    DEFAULT_MAX_MATCHES,
    MAX_LINE_CHARS,
    SKIP_DIRS,
)
from tools.file_tools.write_file import DEFAULT_MAX_WRITE_SIZE


def _resolve_compact_mode(settings: dict) -> str:
    """The chat engine's shared resolver, imported lazily (see the
    ``from_user_settings`` call site for the cycle rationale).
    """
    from ralphman.chat_engine.context import resolve_compact_mode
    return resolve_compact_mode(settings)


@dataclass
class SubagentSettings:
    """Configuration for one :func:`ralphman.subagent.runner.run_subagent`."""

    base_url: str = DEFAULT_BASE_URL
    api_key: str = ""
    model: str = ""
    provider: str = "openai-compatible"
    max_tokens: int = 16384
    #: The user-configured Anthropic thinking budget map
    #: (``{"low", "medium", "high"}`` -> ``budget_tokens``), resolved
    #: from the ``anthropicThinkingBudget*`` settings keys by
    #: :func:`shared.reasoning.default_anthropic_budgets`. ``None``
    #: (no override) keeps the Anthropic client's module defaults.
    anthropic_thinking_budgets: dict | None = None
    #: The subagent's thinking level (``subagentThinkingLevel``): one
    #: of :data:`shared.reasoning.REASONING_EFFORTS`, already
    #: converted from the stored setting (``"auto"`` -> ``None``) by
    #: :func:`shared.reasoning.resolve_effort` in
    #: :meth:`from_user_settings`. ``None`` (unset) omits every
    #: reasoning field from the wire.
    thinking_level: str | None = None
    #: Deliberately very high: the users manage run duration via cancel,
    #: so there is no advertised iteration cap. The guard exists only
    #: as a pathological-loop backstop and may be configured later —
    #: keep it out of user-facing surfaces.
    max_iterations: int = 100_000
    command_timeout: float = 120.0
    max_output: int = 8000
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
    code_tools_max_file_size: int = 1_000_000
    code_outline_max_entries: int = 50
    code_search_def_max_results: int = 20
    code_search_def_max_bytes: int = 102_400
    code_search_node_max_results: int = 20
    code_edit_node_max_replacements: int = 50
    code_workspace_languages: list | None = None
    #: Workspace-relative prompt files injected into the system prompt
    #: as guidance sections (the loop's ``promptFiles`` pattern).
    prompt_files: list[str] | None = None
    prompt_file_limit: int = 8000
    project_guidance_hint: str = (
        "The following files contain project conventions. Follow them "
        "when writing or editing code."
    )
    #: The raw ``skills`` settings value (the per-consumer enable
    #: maps, ``shared/skills.py``) projected from the user's settings:
    #: the runner's ``read_skill`` wiring reads it through its own
    #: ``subagent`` consumer map (everything off by default). ``None``
    #: keeps the resolver's defaults; the resolver is tolerant of
    #: malformed values, so the stored value is passed through without
    #: cleaning here (the loop's ``skills`` field pattern).
    skills: dict | None = None
    #: Workspace-relative folder holding workspace skills (the
    #: ``skillsDir`` key). ``None`` falls back to the resolver's
    #: default (``shared.skills.WORKSPACE_DIR_NAME``).
    skills_dir: str | None = None
    #: Character cap for the compact tool's summary.
    compact_summary_max_chars: int = 8000
    #: The compaction view mode: ``"strip"`` (the default),
    #: ``"placeholder"``, or ``"truncate"`` — the chat's
    #: ``compactMode`` setting, read from the same user settings.
    #: ``from_user_settings`` normalizes the value so this field only
    #: ever holds a resolved mode string (the chat engine's resolver
    #: semantics).
    compact_mode: str = "strip"
    #: Size of the model's context window in tokens (the loop's
    #: ``Settings.context_window`` default): the runner computes the
    #: token budget (window minus ``max_tokens`` minus the reserve) for
    #: the nudge check.
    #: The raw ``toolPolicy`` settings value (the composable
    #: tool-policy block, ``tools/core/tool_policy.py``), projected
    #: from the user's settings. ``None`` keeps the chain builder's
    #: defaults; the builder is tolerant of malformed values, so the
    #: stored value passes through without cleaning (the loop's
    #: ``tool_policy`` field pattern).
    tool_policy: dict | None = None
    context_window: int = 128000

    def __post_init__(self):
        if self.search_skip_dirs is None:
            self.search_skip_dirs = sorted(SKIP_DIRS)
        if self.prompt_files is None:
            self.prompt_files = ["AGENTS.md"]

    def skills_resolver_settings(self) -> dict:
        """The ``{"skills": ..., "skillsDir": ...}`` view for the resolver.

        The loop's ``_RunState.skills_resolver_settings()`` pattern:
        the resolver reads the per-consumer maps and the workspace
        skills folder from this projection, never from the whole
        settings object.
        """
        return {"skills": self.skills, "skillsDir": self.skills_dir}

    @classmethod
    def from_user_settings(cls, settings: dict) -> SubagentSettings:
        """Build one settings object from the user's settings file.

        The key mapping mirrors the chat engine's (``chat_api.turns``
        binds these same keys into every turn; the classifier reads
        ``provider``/``baseUrl``/``model`` from this same store): ALL
        inference surfaces must respect the user's provider, endpoint,
        and model setting — an un-wired caller silently falls back to
        the openai-compatible default endpoint, which is exactly the
        drift this factory prevents.
        """
        return cls(
            base_url=str(settings.get("baseUrl") or ""),
            model=str(settings.get("model") or ""),
            provider=str(settings.get("provider") or "openai-compatible"),
            max_tokens=int(settings.get("maxTokens", 16384)),
            # The user-configured Anthropic thinking budgets, resolved
            # from the settings keys (per-level fallback to the module
            # defaults inside the resolver).
            anthropic_thinking_budgets=default_anthropic_budgets(settings),
            # "auto" (the stored default) converts to None — no
            # reasoning field on the wire; an explicit level passes
            # through verbatim ("none" included).
            thinking_level=resolve_effort(settings.get("subagentThinkingLevel")),
            command_timeout=float(settings.get("commandTimeout", 120.0)),
            max_output=int(settings.get("maxOutput", 8000)),
            poll_interval=float(settings.get("pollInterval",
                                             DEFAULT_POLL_INTERVAL)),
            kill_grace_timeout=float(settings.get(
                "killGraceTimeout", DEFAULT_KILL_GRACE_TIMEOUT)),
            taskkill_timeout=float(settings.get(
                "taskkillTimeout", DEFAULT_TASKKILL_TIMEOUT)),
            max_write_size=int(settings.get("maxWriteSize",
                                            DEFAULT_MAX_WRITE_SIZE)),
            max_edit_hunks=int(settings.get("maxEditHunks",
                                            DEFAULT_MAX_HUNKS)),
            read_image_max_size=int(settings.get(
                "readImageMaxSizeMB", 10)) * 1024 * 1024,
            search_skip_dirs=list(settings.get(
                "searchSkipDirs") or sorted(SKIP_DIRS)),
            search_context_lines=int(settings.get(
                "searchContextLines", DEFAULT_CONTEXT_LINES)),
            search_max_matches=int(settings.get(
                "searchMaxMatches", DEFAULT_MAX_MATCHES)),
            search_line_max_chars=int(settings.get(
                "searchLineMaxChars", MAX_LINE_CHARS)),
            code_tools_max_file_size=int(settings.get(
                "codeToolsMaxFileSize", 1_000_000)),
            code_outline_max_entries=int(settings.get(
                "codeOutlineMaxEntries", 50)),
            code_search_def_max_results=int(settings.get(
                "codeSearchDefMaxResults", 20)),
            code_search_def_max_bytes=int(settings.get(
                "codeSearchDefMaxBytes", 102_400)),
            code_search_node_max_results=int(settings.get(
                "codeSearchNodeMaxResults", 20)),
            code_workspace_languages=settings.get(
                "codeToolsWorkspaceLanguages"),
            prompt_files=list(settings.get("promptFiles") or ["AGENTS.md"]),
            prompt_file_limit=int(settings.get("promptFileLimit", 8000)),
            skills=settings.get("skills"),
            skills_dir=(str(settings["skillsDir"])
                        if settings.get("skillsDir") else None),
            project_guidance_hint=str(settings.get(
                "projectGuidanceHint") or cls.project_guidance_hint),
            compact_summary_max_chars=int(settings.get(
                "compactSummaryMaxChars", 8000)),
            # Normalized through the chat engine's shared resolver at
            # construction: the field only ever holds a resolved mode
            # string, so a malformed user value degrades to strip
            # exactly like the chat turn. The import is function-local:
            # ``ralphman.chat_engine``'s import chain reaches this
            # package, so a module-level import would be circular.
            compact_mode=_resolve_compact_mode(settings),
            tool_policy=settings.get("toolPolicy"),
            context_window=int(settings.get("contextWindow", 128000)),
        )
