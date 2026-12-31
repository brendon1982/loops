#!/usr/bin/env python3
"""The :class:`Coordinator` class: the feature lifecycle brain.

The coordinator is the brain of the feature-level work — a sibling of
the goal scheduler (:mod:`ralphman.scheduler`), not a rewrite of it.
It owns:

* **Rollup detection** — when all of a feature's goal cards are
  ``done`` (and the feature is ``running``), the feature moves
  straight to ``complete``. The hook is the scheduler's result
  application (``Scheduler.on_card_done``), so rollup is immediate —
  no polling.
* **Goal failure handling** — a failed goal card sets the feature's
  ``needs_attention`` flag (the feature stays ``wip``/``running``);
  the flag clears automatically when no ``failed`` cards remain.
* **Feature status transitions** — ``draft → running`` (first goal
  created or the user starts it), ``running → complete`` (all cards
  done). A failed goal is flag-only (``needs_attention``); the
  feature keeps its status. Every transition is recorded in the
  feature history.

The class body is composed from focused mixins (this module keeps the
constructor, the housekeeping thread lifecycle, and the small store/
settings helpers):

* :mod:`ralphman.coordinator.feature_state` — the scheduler hooks,
  attention refresh, eligibility/ordering, status transitions, and
  the startup stranded-status remap;
* :mod:`ralphman.coordinator.publish` — the best-effort board-channel
  and event-topic publishes for coordinator-driven transitions.

The coordinator's own daemon thread does only the cheap periodic
work: the attention-flag refresh (clearing the flag when no
``failed`` cards remain), the watch-dispatcher sweep backstop, and
the startup remap of features left stranded in retired statuses
(``reviewing`` / ``attention``).

Eligibility (installed on the scheduler by the wiring layer)
------------------------------------------------------------

The coordinator installs a ``Scheduler.eligibility`` hook
(:meth:`Coordinator.card_eligible`) implementing the settled rules:

* a feature with the ``needs_attention`` **flag** set blocks the
  **whole queue** — no feature-scoped card is eligible while any
  feature carries the flag (a failed goal leaves the tree in an
  unknown state; the flag clears automatically once no ``failed``
  cards remain, and the halt lifts with it);
* among eligible cards, the goal whose feature has the **lowest
  position** wins (FIFO by feature position); within a feature, the
  lowest-position goal. Every card carries a ``feature_id`` (the
  store requires a feature parent), so eligibility is always
  evaluated against the card's feature.

Crash recovery
--------------

:meth:`Coordinator.recover` (server startup) remaps any feature left
stranded in a retired status — ``reviewing`` moves to ``complete``
when every one of its cards is done and back to ``running``
otherwise, and ``attention`` (flag-only now) moves to ``running``.
It also runs the startup cursor hygiene (:meth:`events_log.EventLog.reset_lagging_cursors`),
so a restart never strands a durable-queue consumer behind the pruned window.
"""

from __future__ import annotations

import logging
import sys
import threading

try:
    from ralphman import board as board_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module

from .constants import REFRESH_INTERVAL, STOP_GRACE_TIMEOUT

logger = logging.getLogger("ralphman.coordinator")
from .defaults import _default_settings
from .feature_state import FeatureStateMixin
from .health import (
    publish_coordinator_heartbeat,
    coordinator_health_data,
)
from .worktree_hooks import WorktreeMixin


class Coordinator(FeatureStateMixin, WorktreeMixin):
    """The feature lifecycle coordinator over a :class:`BoardStore`.

    ``settings_provider`` is a zero-argument callable returning the
    current settings dict (a test seam).

    The worktree seams (all optional; production defaults come from
    :mod:`ralphman.worktree`, :mod:`ralphman.source_root`, and
    :data:`paths.WORKTREE_ROOT_DIR`) let tests inject fakes at every
    external boundary — no real git in coordinator tests:

    * ``source_base`` — override for the real source checkout base;
    * ``worktree_root`` — override for the worktree root directory;
    * ``worktree_create`` / ``worktree_remove`` — callables replacing
      :func:`ralphman.worktree.create_worktree` /
      :func:`ralphman.worktree.remove_worktree`;
    * ``worktree_create_reuse`` — callable replacing
      :func:`ralphman.worktree.create_worktree_for_branch` (re-attach
      an existing branch without ``-b``);
    * ``worktree_branch_exists`` / ``worktree_branch_is_ancestor`` /
      ``worktree_branch_delete`` — callables replacing
      :func:`ralphman.worktree.branch_exists` /
      :func:`ralphman.worktree.branch_is_ancestor` /
      :func:`ralphman.worktree.delete_branch`;
    * ``worktree_dir_exists`` — callable replacing the ``os.path.isdir``
      presence test for a worktree directory;
    * ``head_sha`` — callable returning the base checkout's HEAD sha.
    """

    def __init__(self, store, *, settings_provider=None,
                 board_path: str = None, workspace=None,
                 refresh_interval: float = None,
                 cancel_event: threading.Event = None,
                 watch_sweep=None, health_bus=None,
                 source_base=None, worktree_root=None,
                 worktree_create=None, worktree_remove=None,
                 head_sha=None, worktree_create_reuse=None,
                 worktree_branch_exists=None,
                 worktree_branch_is_ancestor=None,
                 worktree_branch_delete=None,
                 worktree_dir_exists=None):
        self.store = store
        # The health bus for the per-pass heartbeat (``None``
        # disables publishing); helpers live in :mod:`.health`.
        self.health_bus = health_bus
        # Housekeeping counter surfaced on the heartbeat payload.
        self._passes_completed = 0
        # The watch dispatcher's sweep: a zero-argument
        # callable the housekeeping loop calls periodically as the
        # backstop for transitions that bypassed the hooks. None keeps
        # the loop exactly as before.
        self._watch_sweep = watch_sweep
        self._settings_provider = settings_provider or _default_settings
        self._board_path = board_path
        self._workspace = workspace
        # Worktree lifecycle seams (see the class docstring); None
        # keeps the production defaults from the helper modules.
        self._source_base = source_base
        self._worktree_root = worktree_root
        self._worktree_create_fn = worktree_create
        self._worktree_remove_fn = worktree_remove
        self._head_sha_fn = head_sha
        # Re-creation seams: the creation policy verifies the branch
        # state behind a deleted worktree directory (see
        # :mod:`.worktree_hooks`); None keeps the production defaults.
        self._worktree_create_reuse_fn = worktree_create_reuse
        self._worktree_branch_exists_fn = worktree_branch_exists
        self._worktree_branch_is_ancestor_fn = worktree_branch_is_ancestor
        self._worktree_branch_delete_fn = worktree_branch_delete
        self._worktree_dir_exists_fn = worktree_dir_exists
        self._refresh_interval = refresh_interval or REFRESH_INTERVAL
        self._cancel_event = cancel_event or threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()

    # -- lifecycle ----------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """True while the coordinator's housekeeping thread is alive."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """Start the housekeeping thread. No-op when already running."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, name="ralphman-coordinator", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = STOP_GRACE_TIMEOUT) -> None:
        """Stop the housekeeping thread.

        Safe to call when not running. The join is bounded: a thread
        still alive after the grace period is abandoned (logged) —
        shutdown must never block on a housekeeping loop that ignores
        its stop event.
        """
        self._stop_event.set()
        self._cancel_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
            if thread.is_alive():
                print("coordinator: housekeeping thread still running after "
                      "the bounded drain (%.1fs); abandoning it (daemon "
                      "thread, it exits on its own)." % (timeout,),
                      file=sys.stderr, flush=True)
        with self._lock:
            self._thread = None

    def _run(self) -> None:
        """The housekeeping thread body: attention refresh + watch sweep.

        Survival policy: unchanged — the loop survives a
        single bad pass (the per-step ``except`` below is the existing
        contract), but the swallow is no longer silent: each raising
        step is logged at error level with the subsystem name and
        traceback. A ``BaseException`` crash kills the thread after a
        critical record naming the subsystem. Every pass publishes a
        heartbeat (``healthy``, or ``degraded`` when a step raised) —
        see :mod:`.health` for the payload and settled decisions.
        """
        try:
            while not self._stop_event.is_set():
                errors = []
                try:
                    self.refresh_attention()
                except Exception as exc:
                    logger.error("coordinator: attention refresh raised",
                                 exc_info=True)
                    errors.append("%s: %s" % (type(exc).__name__, exc))
                # Backstop: re-evaluate pending watch
                # subscriptions so transitions that bypassed the hooks
                # (manual DB moves, direct store writes) still fire.
                # The sweep is a backstop, not the primary mechanism —
                # the hook path is.
                if self._watch_sweep is not None:
                    try:
                        self._watch_sweep()
                    except Exception as exc:
                        logger.error("coordinator: watch sweep raised",
                                     exc_info=True)
                        errors.append("%s: %s" % (type(exc).__name__, exc))
                self._passes_completed += 1
                publish_coordinator_heartbeat(
                    self, "degraded" if errors else "healthy",
                    error="; ".join(errors) if errors else None)
                if self._stop_event.wait(self._refresh_interval):
                    break
        except BaseException:
            logger.critical("coordinator thread died", exc_info=True)
            raise

    # -- helpers ----------------------------------------------------------------

    def _health_data(self) -> dict:
        """The heartbeat payload; delegates to :func:`.health` helpers."""
        return coordinator_health_data(self)

    def _board_db_path(self) -> str:
        if self._board_path:
            return self._board_path
        try:
            import paths
            return paths.BOARD_DB_FILE
        except Exception:  # noqa: BLE001 - fall back to the module default
            return board_module.BOARD_DB

    def _settings(self) -> dict:
        try:
            return self._settings_provider() or {}
        except Exception:  # noqa: BLE001 - defaults keep the run alive
            return {}
