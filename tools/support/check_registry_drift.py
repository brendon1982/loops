#!/usr/bin/env python3
"""Compare control-plane registry entries against the real filesystem.

Each registry entry *declares* the final multi-workspace layout (see
``ralphman/registry/drift.py``): the workspace directory, the data
location, the optional dist location, and the launch command template.
After a relocation (or any filesystem change) the declaration can drift
from reality — a directory deleted, a half-done move, a stale checkout.
This tool reads the registry and reports every entry whose declared
layout no longer matches what is on disk.

Registry resolution
-------------------
* ``--registry-path <file>`` checks exactly that registry database;
* ``--data-dir <dir>`` checks ``<dir>/registry.db``;
* with neither, the control plane's own data directory is used
  (``paths.DATA_DIR/registry.db``).

Exit codes
----------
* 0 — every entry's declared layout matches reality (verdict ``ok``);
* 1 — at least one entry drifted, the registry file does not exist, or
  the registry cannot be opened (operational error).

Run with:  python tools/support/check_registry_drift.py --help
"""

from __future__ import annotations

import argparse
import os
import sys

# Standalone entry point: ``python tools/support/check_registry_drift.py``
# from a bare checkout has no ``src/`` on the path, so the bootstrap's
# dotted import cannot resolve yet. Load the bootstrap module by file
# location first (no sys.path mutation here -- the bootstrap is the
# sanctioned seam); it then puts ``src/`` and the repo root on the path
# and the dotted import below resolves.
_REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))
import importlib.util

_bootstrap_spec = importlib.util.spec_from_file_location(
    "ralphman_testing_bootstrap",
    os.path.join(_REPO_ROOT, "src", "ralphman", "testing", "bootstrap.py"))
_bootstrap_module = importlib.util.module_from_spec(_bootstrap_spec)
_bootstrap_spec.loader.exec_module(_bootstrap_module)

from ralphman.testing import bootstrap  # noqa: F401,E402
from ralphman.registry.drift import check_registry_drift  # noqa: E402
from ralphman.registry.store import (  # noqa: E402
    DEFAULT_DB_FILENAME,
    RegistryStore,
)


def _resolve_registry_path(args) -> str:
    """Pick the registry database to check, honouring the flag order."""
    if args.registry_path:
        return args.registry_path
    data_dir = args.data_dir
    if not data_dir:
        from ralphman import paths
        data_dir = paths.DATA_DIR
    return os.path.join(data_dir, DEFAULT_DB_FILENAME)


def main(argv=None, exists=None) -> int:
    parser = argparse.ArgumentParser(
        description="Report registry entries whose declared layout "
                    "(workspace directory, data location, dist location) "
                    "does not match the filesystem.")
    parser.add_argument(
        "--registry-path",
        help="registry database file to check "
             "(overrides --data-dir and the control plane's data dir)")
    parser.add_argument(
        "--data-dir",
        help="data directory holding the registry database "
             "(default: the control plane's own data directory)")
    args = parser.parse_args(argv)

    registry_path = _resolve_registry_path(args)
    if not os.path.isfile(registry_path):
        print("No registry database at %s — nothing to check."
              % registry_path, file=sys.stderr)
        return 1

    try:
        store = RegistryStore(registry_path)
    except Exception as exc:
        print("Cannot open registry %s: %s" % (registry_path, exc),
              file=sys.stderr)
        return 1

    report = check_registry_drift(store.list_entries(), exists=exists)
    for entry_report in report["entries"]:
        verdict = entry_report["verdict"]
        label = entry_report.get("name") or entry_report["workspace_id"]
        print("%-8s %s (%s)" % (verdict.upper(), label,
                                entry_report["workspace_id"]))
        for finding in entry_report["findings"]:
            print("  - %s" % finding)
    print("Checked %d entr%s: verdict %s."
          % (report["checked"],
             "y" if report["checked"] == 1 else "ies",
             report["verdict"]))
    return 0 if report["verdict"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
