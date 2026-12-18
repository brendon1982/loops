#!/usr/bin/env python3
"""Drift check: registry entry declared paths vs. the real filesystem.

A registry entry *declares* the final multi-workspace layout: the
workspace directory (the source checkout), the data location (where
the data was relocated to), the optional dist location (the
distribution artifact), and the optional launch command template. The
declared layout can drift from reality — a directory deleted, a
relocation half-done, an entry pointing at a stale checkout — so this
module compares the declaration against the filesystem and reports the
difference per entry.

The check is deliberately conservative:

* ``workspace_directory`` and ``data_dir`` must exist; a missing one
  is a drift finding ("declared path does not exist");
* ``dist_dir`` is optional — empty means "the control plane's own
  checkout runs the instance" and is never checked; a set dist
  location must exist like the others;
* ``launch_command`` is only checked to be parseable (a declared
  template the launch manager cannot split is a finding);
* every declared path must be absolute (a relative declaration cannot
  be verified and is a finding in its own right).

The verdict is ``ok`` when there are no findings, else ``drift``. The
module is pure: the caller supplies the store (or entries) and the
path-existence predicate, so tests inject fakes and never touch the
real filesystem outside their temp dirs.
"""

from __future__ import annotations

import os

#: The fields whose declared value must be an existing directory.
_REQUIRED_PATH_FIELDS = ("workspace_directory", "data_dir")

#: The optional fields that must be existing directories when set.
_OPTIONAL_PATH_FIELDS = ("dist_dir", "worktree_root")


def check_entry_drift(entry: dict, exists=None) -> dict:
    """Compare one registry entry's declared layout against reality.

    ``exists`` is the injectable path-existence predicate (defaults to
    :func:`os.path.isdir`); tests inject a scripted set. Returns a
    report dict:

    ``{"workspace_id", "name", "verdict": "ok"|"drift", "findings":
    [str, ...], "checked": {"field": path, ...}}``

    ``findings`` is empty exactly when the verdict is ``ok``.
    """
    if exists is None:
        exists = os.path.isdir
    findings = []
    checked = {}
    for field in _REQUIRED_PATH_FIELDS:
        path = (entry.get(field) or "").strip()
        checked[field] = path
        if not path:
            findings.append("%s is empty." % field)
            continue
        if not os.path.isabs(path):
            findings.append(
                "%s is not an absolute path: %s" % (field, path))
            continue
        if not exists(path):
            findings.append(
                "%s does not exist on disk: %s" % (field, path))
    for field in _OPTIONAL_PATH_FIELDS:
        path = (entry.get(field) or "").strip()
        checked[field] = path
        if not path:
            continue  # unset is a legal state (derived default applies)
        if not os.path.isabs(path):
            findings.append(
                "%s is not an absolute path: %s" % (field, path))
            continue
        if not exists(path):
            findings.append(
                "%s does not exist on disk: %s" % (field, path))
    command = (entry.get("launch_command") or "").strip()
    if command:
        import shlex
        try:
            shlex.split(command)
        except ValueError as exc:
            findings.append(
                "launch_command cannot be parsed as argv: %s (%s)"
                % (command, exc))
    return {
        "workspace_id": entry.get("id", ""),
        "name": entry.get("name", ""),
        "verdict": "ok" if not findings else "drift",
        "findings": findings,
        "checked": checked,
    }


def check_registry_drift(entries: list, exists=None) -> dict:
    """Check every registry entry; returns the aggregate report.

    ``{"verdict": "ok"|"drift", "checked": <n>, "entries": [report,
    ...]}`` — one per-entry report in input order.
    """
    reports = [check_entry_drift(entry, exists=exists) for entry in entries]
    drifted = any(report["verdict"] != "ok" for report in reports)
    return {
        "verdict": "drift" if drifted else "ok",
        "checked": len(reports),
        "entries": reports,
    }
