#!/usr/bin/env python3
"""Unit tests for the registry declared-layout drift check.

Covers :mod:`ralphman.registry.drift` against a scripted
path-existence predicate — no real filesystem access outside the
module's own ``os.path`` string checks:

* the ok verdict for a complete declaration;
* findings for missing required / optional directories, relative
  declarations, empty required fields, and unparseable launch
  commands;
* unset optional fields are never checked (the derived default
  applies);
* the aggregate report's verdict, count, and per-entry ordering.

Run with:  python -m unittest ralphman.tests.registry.test_registry_drift -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman.registry.drift import (  # noqa: E402
    check_entry_drift,
    check_registry_drift,
)


def _entry(**overrides):
    """A complete, on-disk entry declaration (the ok baseline)."""
    values = {
        "id": "a" * 32,
        "name": "alpha",
        "workspace_directory": "C:/workspaces/alpha",
        "data_dir": "C:/relocated/alpha-data",
        "worktree_root": "",
        "dist_dir": "",
        "launch_command": "",
        "port": 8100,
    }
    values.update(overrides)
    return values


def _all_exist(path):
    """A predicate that says every absolute path exists."""
    return True


class CheckEntryDriftTest(unittest.TestCase):
    """One entry's declared layout vs. a scripted filesystem."""

    def test_ok_when_everything_declared_exists(self):
        report = check_entry_drift(_entry(), exists=_all_exist)
        self.assertEqual(report["verdict"], "ok")
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["workspace_id"], "a" * 32)
        self.assertEqual(report["name"], "alpha")
        self.assertEqual(report["checked"]["workspace_directory"],
                         "C:/workspaces/alpha")
        self.assertEqual(report["checked"]["data_dir"],
                         "C:/relocated/alpha-data")

    def test_missing_required_directory_is_a_finding(self):
        existing = {"C:/workspaces/alpha"}
        report = check_entry_drift(_entry(), exists=existing.__contains__)
        self.assertEqual(report["verdict"], "drift")
        joined = " ".join(report["findings"])
        self.assertIn("data_dir does not exist", joined)
        self.assertNotIn("workspace_directory does not exist", joined)

    def test_empty_required_field_is_a_finding(self):
        for field in ("workspace_directory", "data_dir"):
            with self.subTest(field=field):
                report = check_entry_drift(_entry(**{field: ""}),
                                           exists=_all_exist)
                self.assertEqual(report["verdict"], "drift")
                self.assertIn("%s is empty." % field, report["findings"])

    def test_relative_declaration_is_a_finding(self):
        report = check_entry_drift(
            _entry(data_dir="relative/data"), exists=_all_exist)
        self.assertEqual(report["verdict"], "drift")
        self.assertIn("data_dir is not an absolute path",
                      " ".join(report["findings"]))

    def test_optional_fields_unset_are_never_checked(self):
        # Unset dist_dir / worktree_root are legal states (the derived
        # default applies) — the predicate must not be consulted for
        # them. With the required paths present, a predicate that fails
        # everything proves it: if an unset optional field were checked,
        # a finding would appear.
        existing = {"C:/workspaces/alpha", "C:/relocated/alpha-data"}
        report = check_entry_drift(_entry(), exists=existing.__contains__)
        self.assertEqual(report["verdict"], "ok")
        self.assertEqual(report["findings"], [])

    def test_set_dist_dir_must_exist(self):
        existing = {"C:/workspaces/alpha", "C:/relocated/alpha-data"}
        report = check_entry_drift(
            _entry(dist_dir="C:/dist"), exists=existing.__contains__)
        self.assertEqual(report["verdict"], "drift")
        self.assertIn("dist_dir does not exist",
                      " ".join(report["findings"]))

    def test_set_worktree_root_must_exist(self):
        report = check_entry_drift(
            _entry(worktree_root="C:/wt"), exists=_all_exist)
        self.assertEqual(report["verdict"], "ok")
        report = check_entry_drift(
            _entry(worktree_root="C:/wt"), exists=lambda p: False)
        self.assertEqual(report["verdict"], "drift")
        self.assertIn("worktree_root does not exist",
                      " ".join(report["findings"]))

    def test_unparseable_launch_command_is_a_finding(self):
        # An unterminated quote cannot be split into argv.
        report = check_entry_drift(
            _entry(launch_command='python "server.py'), exists=_all_exist)
        self.assertEqual(report["verdict"], "drift")
        self.assertIn("launch_command cannot be parsed",
                      " ".join(report["findings"]))

    def test_parseable_launch_command_adds_no_finding(self):
        report = check_entry_drift(
            _entry(launch_command="python server.py --root ."),
            exists=_all_exist)
        self.assertEqual(report["verdict"], "ok")

    def test_findings_accumulate_across_fields(self):
        report = check_entry_drift(
            _entry(data_dir="rel", dist_dir="C:/dist"),
            exists=lambda p: False)
        self.assertEqual(report["verdict"], "drift")
        self.assertGreaterEqual(len(report["findings"]), 3)


class CheckRegistryDriftTest(unittest.TestCase):
    """The aggregate report over several entries."""

    def test_aggregate_ok_when_every_entry_is_ok(self):
        entries = [_entry(id="a" * 32), _entry(id="b" * 32, name="beta",
                                               data_dir="C:/d2",
                                               workspace_directory="C:/w2")]
        report = check_registry_drift(entries, exists=_all_exist)
        self.assertEqual(report["verdict"], "ok")
        self.assertEqual(report["checked"], 2)
        self.assertEqual([e["verdict"] for e in report["entries"]],
                         ["ok", "ok"])

    def test_aggregate_drifts_when_one_entry_drifts(self):
        entries = [_entry(id="a" * 32),
                   _entry(id="b" * 32, name="beta", data_dir="")]
        report = check_registry_drift(entries, exists=_all_exist)
        self.assertEqual(report["verdict"], "drift")
        self.assertEqual([e["verdict"] for e in report["entries"]],
                         ["ok", "drift"])

    def test_empty_registry_is_ok(self):
        report = check_registry_drift([], exists=_all_exist)
        self.assertEqual(report["verdict"], "ok")
        self.assertEqual(report["checked"], 0)
        self.assertEqual(report["entries"], [])


if __name__ == "__main__":
    unittest.main()
