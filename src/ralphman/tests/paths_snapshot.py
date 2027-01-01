#!/usr/bin/env python3
"""Shared ``paths`` snapshot helper for the test suite.

``paths.configure()`` mutates every module-level attribute it declares
``global`` (path constants, the lazily built stores, and the in-server
scheduler / coordinator / consumer slots). A test that snapshots only
part of that list and restores it in ``tearDown`` leaves the
un-snapshotted globals pointing at the temp dir — or, worse, a later
test's ``configure()`` stops a consumer a previous test wired.

This module is the single canonical source for that list:

* :data:`PATH_ATTRS` — every mutable ``paths`` attribute, derived
  automatically from ``paths.configure.__code__.co_varnames`` (the
  ``global`` declarations) so a new attribute added to ``configure()``
  is covered without editing this file.
* :func:`snapshot_paths` / :func:`restore_paths` — capture and
  restore the full set.
* :class:`PathsSnapshotMixin` — ``setUp``/``tearDown`` wiring for
  ``unittest.TestCase`` subclasses.

The per-module ``_PATH_ATTRS`` tuples in the test modules are aliases
of :data:`PATH_ATTRS` (kept so existing imports keep working).
"""

from __future__ import annotations

import os

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman import paths


def _derive_path_attrs() -> tuple:
    """Every attribute ``paths.configure()`` declares ``global``.

    ``co_varnames`` holds the function's locals (its parameters);
    ``co_names`` holds every name the body references, which includes
    the names of all ``global`` declarations. The intersection is
    therefore exactly the mutable surface — and filtering out the
    parameter names keeps imported helpers (``os``, ``abspath``,
    ``join``, ...) out of the snapshot.
    """
    code = paths.configure.__code__
    params = set(code.co_varnames[:code.co_argcount])
    # Names that are not mutable ``paths`` state: imported helpers and
    # sibling modules read inside configure(), builtin/local names
    # resolved at runtime, and method names only invoked on other
    # objects (``store.close()``, ``scheduler.stop()``). ``co_names``
    # cannot tell an assignment target from a plain read, so anything
    # not declared ``global`` must be excluded here; the derivation is
    # cross-checked against the module's real attributes below so a
    # misclassification fails loudly at import instead of in the tests.
    # The dotted entry is the IMPORT_NAME constant of configure()'s lazy
    # ``import ralphman.scheduler_service`` (the local binding itself is
    # covered by ``scheduler_service`` above).
    read_only = {
        "os", "path", "abspath", "dirname", "join", "makedirs",
        "loop_settings", "board_module", "ChatStore", "BoardStore",
        "SettingsStore", "instance_suffix", "source_root",
        "resolve_worktree_root",
        "close", "stop", "stop_hook",
        "__name__", "Exception", "debug", "getLogger",
        "logging", "scheduler_service", "ralphman", "stop_browser_heartbeat",
        "ralphman.scheduler_service",
    }
    derived = set(code.co_names) - params - read_only
    # Every derived name must actually be a ``paths`` attribute that
    # configure() may mutate; ``__name__`` and the dotted import roots
    # (``ralphman``, from lazy ``import ralphman.<pkg>`` statements
    # inside configure()'s helpers) are the builtin-like exceptions
    # kept for parity with the module namespace.
    phantom = {n for n in derived if not hasattr(paths, n)}
    phantom -= {"__name__", "ralphman"}
    if phantom:
        raise RuntimeError(
            "paths_snapshot derivation picked up non-attribute names: %s"
            % sorted(phantom))
    return tuple(sorted(derived))


#: The canonical snapshot list: every mutable ``paths`` attribute.
PATH_ATTRS = _derive_path_attrs()


def snapshot_paths() -> dict:
    """Capture every mutable ``paths`` attribute (name -> value)."""
    return {name: getattr(paths, name) for name in PATH_ATTRS}


def restore_paths(saved: dict) -> None:
    """Restore a :func:`snapshot_paths` capture onto ``paths``."""
    for name, value in saved.items():
        setattr(paths, name, value)


class PathsSnapshotMixin:
    """Snapshot ``paths`` in ``setUp``, restore it in ``tearDown``.

    Subclasses that override ``setUp``/``tearDown`` must call
    ``super()``; the snapshot is taken before the subclass body runs
    and restored after it.
    """

    def setUp(self):
        self._paths_saved = snapshot_paths()
        super().setUp()

    def tearDown(self):
        super().tearDown()
        restore_paths(self._paths_saved)
