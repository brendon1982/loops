"""Per-run bookkeeping shared by the loop engine helpers.

Split out of the former ``ralphman/loop/engine.py``: the mutable
:class:`_RunState` dataclass plus the shell-triple resolution helper
shared with the agent runner.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from ralphman.shared.shell_triple import resolve_shell as _resolve_shell

from .progress_store import ProgressStore
from .settings import Settings
from .sinks import EventSink

logger = logging.getLogger(__name__)


@dataclass
class _RunState:
    """Mutable per-run bookkeeping shared by the engine helpers."""

    sink: EventSink
    workspace: Path
    settings: Settings
    cancel_event: threading.Event
    shell: list[str]
    shell_kind: str
    shell_label: str
    #: Steps taken in the *current* iteration. Reset at the start of
    #: every iteration (see :func:`ralphman.loop.engine.run_loop`) so
    #: ``iteration_finish`` records a per-iteration count, matching the
    #: per-iteration ``step`` numbering in the events table and the UI's
    #: per-iteration display.
    iteration_steps: int = 0
    #: Steps taken across the whole run: the sum of every iteration's
    #: ``iteration_steps``. Kept for run-level reporting; the per-iteration
    #: count recorded by ``iteration_finish`` comes from
    #: ``iteration_steps``.
    steps: int = 0
    #: Per-iteration token total: the sum of ``completion_tokens``
    #: across every model call in the current iteration whose usage was
    #: known (completion-only; prompt tokens are the running
    #: context and are never summed). ``None`` when no call in the
    #: iteration reported usage. Passed to ``iteration_finish``.
    iteration_tokens: int | None = None
    #: The raw ``{"prompt_max", "completion"}`` accumulator behind
    #: ``iteration_tokens``, kept so the shared helper can
    #: fold in the peak prompt size even though only the completion
    #: sum is reported. ``None`` until the first usable call.
    _token_total: dict | None = None
    #: Per-run one-shot signal asking the loop to end the current work
    #: phase at the next step boundary and run the dedicated
    #: end-of-iteration progress report (set by the scheduler's
    #: ``force_progress_current``). Observed at step boundaries only;
    #: in-flight tool subprocesses are never killed by it. The latch is
    #: only live between a work-phase step boundary and the iteration's
    #: exit: the engine clears it at entry (a leftover request arrived
    #: mistimed, e.g. during the inter-iteration wait), when the phase
    #: is consumed, and on every exit path, so a request never leaks
    #: into a later iteration.
    force_progress_event: threading.Event = field(
        default_factory=threading.Event)
    started: float = field(default_factory=time.time)
    #: The progress record store (goal C). ``None`` keeps the file-based
    #: PROGRESS.md fallback for standalone CLI use and tests.
    progress_store: ProgressStore | None = None
    session_id: str | None = None
    #: The unique identity of *this* engine run, generated once per
    #: :func:`~ralphman.loop.engine.run_loop` call and stamped onto every
    #: event and iteration row the sink writes. Distinct from
    #: ``session_id``: that one is the host's stable identity for the
    #: card (the browser-tools lease contract) and is deliberately
    #: run-invariant, while this one is fresh for every retry.
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def skills_resolver_settings(self) -> dict:
        """The resolver-shaped settings dict for skill resolution.

        :mod:`shared.skills` reads the ``skills`` per-consumer enable
        maps and the ``skillsDir`` folder out of one settings dict;
        this projects the loop ``Settings`` fields into that shape.
        ``None`` values are tolerated by the resolver (per-consumer
        defaults / the default folder name apply).
        """
        return {"skills": self.settings.skills,
                "skillsDir": self.settings.skills_dir}

    def progress_text(self, progress_path: Path) -> str | None:
        """The progress text for the system prompt.

        With a store, the record comes from the goal database; without
        one, the file fallback reads ``progress_path`` (``None`` when
        missing). The prompt is a best-effort input (the same
        discipline as the comments provider): a failing read — a store
        error or an unreadable file — is logged at debug with the
        traceback and degrades to no progress section instead of
        killing the run.
        """
        try:
            if self.progress_store is not None:
                return self.progress_store.read_for_prompt(
                    limit=self.settings.progress_limit)
            from .context import read_text
            return read_text(progress_path)
        except Exception:  # noqa: BLE001
            logger.debug(
                "progress record read failed; injecting no progress "
                "section",
                exc_info=True)
            return None

    def now(self) -> float:
        return time.time()

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def force_progressed(self) -> bool:
        """True when the end-of-iteration progress signal has been set."""
        return self.force_progress_event.is_set()

    def clear_force_progress(self) -> None:
        """Clear the forced-progress latch.

        The engine calls this at every observation point (see
        :func:`ralphman.loop.steps.run_iteration`): a request valid
        only for its iteration is consumed when the work phase ends
        early, and discarded when it arrives mistimed (during a
        progress phase, between iterations, or after the phase already
        started) instead of inheriting into the next iteration.
        """
        self.force_progress_event.clear()

    def emit(self, iteration: int, kind: str, step: int | None,
             payload: dict) -> None:
        self.sink.emit(self.run_id, iteration, kind, step, payload,
                       self.now())


def resolve_shell(shell: list[str] | None,
                  shell_kind: str | None,
                  shell_label: str | None) -> tuple[list[str], str, str]:
    """Re-export of :func:`shared.shell_triple.resolve_shell`."""
    return _resolve_shell(shell, shell_kind, shell_label)
