#!/usr/bin/env python3
"""The registry-call execution surface of the subagent runner.

The settings-to-``execute_tool`` translation (every knob the shared
tool layer accepts, read from the run's :class:`SubagentSettings`)
plus the small argument-parsing helper the tool branches share.
Extracted from the runner so the iteration loop and the terminal
transitions stay readable — same call surface the loop engine's
``execute_calls`` passes, minus the loop registry.
"""

from __future__ import annotations

import json

from ralphman.shared.skills import read_skill_header, read_skill_text
from tools.core import build_default_chain


def parse_arguments(raw_arguments: str) -> dict:
    """Parse tool arguments; ``ValueError`` when not a JSON object."""
    try:
        arguments = json.loads(raw_arguments or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError("not valid JSON: %s" % exc) from exc
    if not isinstance(arguments, dict):
        raise ValueError("arguments must be a JSON object")
    return arguments


def make_read_skill_fn(context):
    """Build the subagent run's ``read_skill(name) -> str`` dispatch
    callable.

    Resolves a skill name against the run's workspace through the
    shared resolver (:mod:`shared.skills`) with the ``subagent``
    consumer's enable map, so the subagent default applies (every
    built-in skill off until the user opts one in). Resolution errors
    (``ValueError``) are converted to the dispatcher's ``error:``
    string convention here. Mirrors the loop side's
    :func:`ralphman.loop.tool_seams.make_read_skill_fn`.
    """
    workspace = context.workspace
    resolver_settings = context.settings.skills_resolver_settings()

    def read_skill_fn(name: str) -> str:
        try:
            content, origin, directory = read_skill_text(
                name, workspace, settings=resolver_settings,
                consumer="subagent")
        except ValueError as exc:
            return "error: %s" % exc
        return read_skill_header(origin, name, directory) + content

    return read_skill_fn


def session_identity(run_id: str) -> str:
    """The per-run browser lease identity handed to tool dispatch.

    The ``run_id`` is durable and unique per run, so ``subagent:<run_id>``
    is a stable, unique host identity — concurrent subagent runs never
    share a lease, and the prefix makes the owner readable in lease
    listings. The tool layer treats it as an opaque string.
    """
    return "subagent:%s" % run_id


def registry_kwargs(context) -> dict:
    """The registry ``execute_tool`` keyword surface, from settings.

    Every knob the shared tool layer accepts (the loop's execution
    call passes the same list from its own settings): process/timeout,
    output caps, write guards, the code-tool surface, the run's
    tool-policy chain (built once per run from the ``toolPolicy``
    projection with the flat-key fallbacks — ``max_output`` fed
    run_command's override), and the per-run host session identity
    (:func:`session_identity`) so browser tools bind a lease owned by
    this run. The compact callable is the run-scoped one
    (:func:`.compaction.make_run_compact_fn`). ``read_skill_fn`` is
    built from the run's settings with the ``subagent`` consumer (the
    loop gates it per-turn; the subagent kwargs surface passes it
    with the rest).
    """
    settings = context.settings
    policy_chain = build_default_chain(
        "subagent", settings.tool_policy, flat_fallbacks={
            "boardToolMaxChars": None,
            "maxOutput": settings.max_output,
        })
    return dict(
        policy_chain=policy_chain,
        # The compact tool's input-validation cap (its argument cap,
        # not a chain ceiling — see host_dispatch's compact branch).
        compact_summary_max_chars=settings.compact_summary_max_chars,
        session_id=session_identity(context.run_id),
        workspace=context.workspace,
        shell=context.shell,
        shell_kind=context.shell_kind,
        timeout=settings.command_timeout,
        max_output=settings.max_output,
        cancel_check=context.cancelled,
        poll_interval=settings.poll_interval,
        kill_grace_timeout=settings.kill_grace_timeout,
        taskkill_timeout=settings.taskkill_timeout,
        max_write_size=settings.max_write_size,
        max_hunks=settings.max_edit_hunks,
        read_image_max_size=settings.read_image_max_size,
        search_skip_dirs=settings.search_skip_dirs,
        search_context_lines=settings.search_context_lines,
        search_max_matches=settings.search_max_matches,
        search_line_max_chars=settings.search_line_max_chars,
        code_outline_max_file_size=settings.code_tools_max_file_size,
        code_outline_max_entries=settings.code_outline_max_entries,
        code_search_def_max_results=settings.code_search_def_max_results,
        code_search_def_max_bytes=settings.code_search_def_max_bytes,
        code_search_node_max_results=settings.code_search_node_max_results,
        code_edit_node_max_replacement_lines=(
            settings.code_edit_node_max_replacements),
        code_workspace_languages=settings.code_workspace_languages,
        compact_fn=context.compact_fn,
        read_skill_fn=make_read_skill_fn(context),
    )
