#!/usr/bin/env python3
"""Job-context resolution for the subagent worker: workspace + settings.

Extracted from the worker monolith (file-size split): the per-job
resolution family — the stored-workspace validation, the legacy
chat-scope/ROOT_DIR chain, the recovery-workspace variant, and the
per-job settings resolution. Pure extraction: every method body is
unchanged, and the worker keeps its own names as thin delegating
methods, so every existing call site and test keeps working.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("ralphman.subagent-worker")


class JobContextResolver:
    """Resolves one job's (or recovery's) workspace and settings.

    ``store`` is the :class:`chats.ChatStore` (chat lookups for the
    legacy workspace chain); ``settings`` the worker's injected
    settings override (``None`` = resolve the server's configured
    settings per job). Held by :class:`~ralphman.subagent.worker.
    SubagentWorker`, which delegates its resolution methods here.
    """

    def __init__(self, store, settings=None):
        self._store = store
        self._settings = settings

    def stored_workspace_or_fail(self, run: dict, stored: str):
        """Validate the run's stored workspace; ``None`` when it is dead.

        A stored scope that no longer exists fails the run with a
        recorded diagnostic (and the failure logged), never silently
        re-scoped. Returns ``None`` when the run was failed here (the
        caller stops); otherwise the stored path itself (the runner
        coerces it to a ``Path``).
        """
        from pathlib import Path  # noqa: PLC0415 - local import like the runner's
        candidate = Path(stored)
        if candidate.is_dir():
            return stored
        error = "workspace does not exist: %s" % stored
        logger.error("subagent run %s: stored workspace is gone (%s); "
                     "run failed", run["id"], stored)
        try:
            self._store.finish_subagent_run(run["id"], "failed",
                                            error=error)
        except Exception:  # noqa: BLE001 - the record may be gone too
            logger.debug("subagent run %s: failed-status write failed",
                         run["id"], exc_info=True)
        return None

    def resolve_settings(self):
        """The run's settings: the injected override, else user settings.

        A ``None`` ``settings`` does NOT mean dataclass defaults: the
        run uses the SERVER's configured settings (the store the chat
        engine and classifier read). Constructed per job so a settings
        change applies to the next job; a failed read degrades to the
        dataclass defaults (logged), never fails the job.
        """
        if self._settings is not None:
            return self._settings
        try:
            from ralphman import paths  # noqa: PLC0415 - lazy, configure() owns it
            from .settings import SubagentSettings
            return SubagentSettings.from_user_settings(
                paths.get_settings_store().load())
        except Exception:  # noqa: BLE001 - a bad settings read is a
            # degraded run (dataclass defaults), never a dead job; the
            # traceback reaches the log with the run-less context this
            # method has.
            logger.warning("subagent worker: settings resolution "
                           "failed; running the job on defaults",
                           exc_info=True)
            from .settings import SubagentSettings
            return SubagentSettings()

    def resolve_workspace(self, chat: dict):
        """The LEGACY workspace chain for run rows with no stored scope.

        Reached only for records whose ``workspace`` column is NULL:
        the chat's scoped root, else ``paths.ROOT_DIR`` (read lazily —
        ``configure()`` owns ``ROOT_DIR``; a reconfigured server's
        default is the one new jobs see). A failed lazy import degrades
        to ``None`` (logged) rather than failing the job.
        """
        scoped_root = chat.get("scoped_root")
        if scoped_root:
            return scoped_root
        try:
            from ralphman import paths  # noqa: PLC0415 - lazy, configure() owns it
            return paths.ROOT_DIR
        except ImportError:
            logger.debug("subagent worker: paths import failed; running "
                         "the job without a workspace fallback", exc_info=True)
            return None

    def recovery_workspace(self, run: dict):
        """The run's workspace for recovery (same resolution as a job).

        The run's stored ``workspace`` wins when set; a stored path
        that no longer exists returns ``None`` (the run cannot work in
        a dead directory — recovery never re-scopes it). Only legacy
        rows (no stored value) walk the chat-scope/ROOT_DIR chain.
        """
        stored = run.get("workspace")
        if stored:
            from pathlib import Path  # noqa: PLC0415 - local like the job path
            candidate = Path(stored)
            if candidate.is_dir():
                return stored
            logger.error("subagent run %s: stored workspace is gone "
                         "(%s); recovery will not re-scope the run",
                         run["id"], stored)
            return None
        try:
            chat = self._store.get_chat(run["chat_id"])
            return self.resolve_workspace(chat)
        except Exception:  # noqa: BLE001 — recovery resolves best-effort
            logger.debug("subagent worker: recovery workspace lookup for "
                         "run %s failed", run["id"], exc_info=True)
            return None
