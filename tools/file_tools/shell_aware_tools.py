"""Build tool lists whose ``run_command`` description names the real shell.

The loop and the chat both offer the ``run_command`` tool to their
model. The static description in ``tools.file_tools.run_command.TOOL_SPEC`` never
names the shell; this module derives a per-session variant from the
*already-resolved* shell triple (what ``tools.file_tools.run_command.detect_shell``
returns, or an injected shell — detection never happens here) so the
description always matches the shell the commands actually execute in.

The builders are pure over their inputs: they return a NEW list with
copied dicts and never mutate the shared module-level spec dicts
(:data:`tools.core.registry_names.CORE_TOOL_SPECS`, the registries'
``TOOLS`` lists), so one session's shell cannot leak into another's.
"""

from __future__ import annotations

import copy
import logging

from tools.file_tools.run_command import TOOL_NAME, build_shell_aware_description

logger = logging.getLogger(__name__)


def shell_aware_specs(specs: list[dict], shell: list[str],
                      shell_kind: str, human_label: str) -> list[dict]:
    """Return ``specs`` with ``run_command``'s description made shell-aware.

    ``shell``/``shell_kind``/``human_label`` are the resolved triple
    passed straight into
    :func:`tools.file_tools.run_command.build_shell_aware_description`. The input
    list and the spec dicts it holds are never mutated; every spec the
    result carries is a fresh copy.

    A ``SystemExit`` from the description build (an unresolvable
    ``RALPH_SHELL`` override raises one from ``detect_shell``) cannot
    happen with an already-resolved triple in normal use, but the guard
    is deliberate: a failure degrades to the static description, logged
    at debug, and must never kill the iteration or the turn.
    """
    result = []
    for spec in specs:
        if spec.get("type") == "function" and \
                spec.get("function", {}).get("name") == TOOL_NAME:
            spec = copy.deepcopy(spec)
            try:
                spec["function"]["description"] = \
                    build_shell_aware_description(shell, shell_kind,
                                                  human_label)
            except (Exception, SystemExit):  # noqa: BLE001 - see docstring
                logger.debug(
                    "shell-aware run_command description unavailable; "
                    "keeping the static description",
                    exc_info=True)
        else:
            spec = copy.deepcopy(spec)
        result.append(spec)
    return result
