#!/usr/bin/env python3
"""HTTP-level tests for the control plane's workspace registry API.

Covers the full lifecycle through ``/api/workspaces[/<id>]`` on the
control plane's real handler (``ControlPlaneHandler`` — the registry
API is control-plane-only): list, create, get, partial update, delete;
the final-layout fields (dist location, launch command template) set /
cleared / validated; the drift check endpoints (per-entry and
registry-wide); plus the validation-to-status mapping (400 for relative
paths, bad ports, missing name, unknown fields, malformed JSON; 409 for
duplicate name / data dir; 404 for unknown ids) and worktree_root
set/disable.

The handler resolves the registry store through ``paths`` at request
time, so each test's path configuration (fresh temp dir, via the
``PathsTemplateMixin`` harness) is honoured by the shared class-level
server. ``data_dir`` always points inside the per-test temp dir: the
registry database must never land in the real data directory.

Run with:  python -m unittest ralphman.tests.registry.test_registry_api -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.control_plane  # noqa: E402
control_plane = ralphman.control_plane  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import PathsTemplateMixin  # noqa: E402
from paths_snapshot import (  # noqa: E402
    PATH_ATTRS,
    restore_paths,
    snapshot_paths,
)
from server_helpers import TEST_POLL_INTERVAL  # noqa: E402

#: A syntactically valid but nonexistent registry entry id.
UNKNOWN_ID = "0123456789abcdef0123456789abcdef"


def _request(url, method="GET", body=None):
    """Perform an HTTP request; returns (status, parsed_json_body)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class RegistryApiTest(PathsTemplateMixin, unittest.TestCase):
    """HTTP-level tests for /api/workspaces CRUD."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()  # class-level board template (harness)
        # One HTTP server for the whole class: the handler resolves the
        # registry store through ``paths`` at request time, so each
        # test's path configuration (fresh temp dir, fresh store) is
        # honoured by the shared server.
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                        control_plane.ControlPlaneHandler)
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        super().tearDownClass()  # remove the class template dir

    def setUp(self):
        super().setUp()  # per-test board template copy (harness)
        self._saved = snapshot_paths()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-registry-api-")
        # The template harness runs ``paths.configure()`` with the
        # ``journal_mode="OFF"`` test-only seam (see
        # ``tools/support/sqlite_conn.py``); ``data_dir`` relocates every
        # runtime file — including the registry database — into the
        # temp dir, so the real data directory is never touched.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # configure() only resets the ``registry_store`` slot; the
        # routes module must re-resolve against the fresh paths, not a
        # stale store from a previous test.
        paths.registry_store = None

    def tearDown(self):
        # Drop this test's lazily built store before restoring the
        # snapshot so it does not leak file handles into the next test.
        paths.registry_store = None
        restore_paths(self._saved)
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()  # remove the per-test board template copy

    # -- helpers -------------------------------------------------------------

    def _create(self, **overrides):
        """POST one entry with sensible defaults; returns its body."""
        body = {
            "name": "alpha",
            "workspace_directory": os.path.join(self.tmpdir, "alpha"),
            "data_dir": os.path.join(self.tmpdir, "alpha-data"),
            "port": 8100,
        }
        body.update(overrides)
        status, result = _request(self.base + "/api/workspaces", "POST",
                                  body)
        self.assertEqual(status, 201, result)
        return result

    # -- lifecycle -----------------------------------------------------------

    def test_list_empty_registry(self):
        status, body = _request(self.base + "/api/workspaces")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"workspaces": []})

    def test_full_lifecycle_create_read_update_delete(self):
        created = self._create(worktree_root=os.path.join(self.tmpdir, "wt"))
        entry_id = created["id"]
        self.assertRegex(entry_id, r"^[0-9a-f]{32}$")
        self.assertEqual(created["name"], "alpha")
        self.assertEqual(created["port"], 8100)

        status, listed = _request(self.base + "/api/workspaces")
        self.assertEqual(status, 200)
        self.assertEqual([e["id"] for e in listed["workspaces"]],
                         [entry_id])

        status, fetched = _request(self.base + "/api/workspaces/" + entry_id)
        self.assertEqual(status, 200)
        self.assertEqual(fetched, created)

        status, updated = _request(
            self.base + "/api/workspaces/" + entry_id, "PUT",
            {"port": 8200})
        self.assertEqual(status, 200)
        self.assertEqual(updated["port"], 8200)
        self.assertEqual(updated["name"], "alpha")

        status, body = _request(self.base + "/api/workspaces/" + entry_id,
                                "DELETE")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True})

        status, _ = _request(self.base + "/api/workspaces/" + entry_id)
        self.assertEqual(status, 404)

    # -- create-time default resolution ---------------------------------------

    def test_post_with_only_name_and_workspace_directory_resolves_defaults(self):
        status, created = _request(
            self.base + "/api/workspaces", "POST",
            {"name": "resolved",
             "workspace_directory": os.path.join(self.tmpdir, "resolved")})
        self.assertEqual(status, 201, created)
        # Both resolved fields come back concrete and well-formed.
        self.assertIsInstance(created["data_dir"], str)
        self.assertTrue(os.path.isabs(created["data_dir"]),
                        created["data_dir"])
        self.assertIn("RalphMan", created["data_dir"])
        self.assertIsInstance(created["port"], int)
        self.assertNotIsInstance(created["port"], bool)
        self.assertGreaterEqual(created["port"], 8000)
        self.assertLessEqual(created["port"], 65535)
        # And the stored record is the resolved entry.
        status, fetched = _request(
            self.base + "/api/workspaces/" + created["id"])
        self.assertEqual(status, 200)
        self.assertEqual(fetched, created)

    # -- final-layout fields: dist location + launch command -------------------

    def test_dist_dir_and_launch_command_round_trip(self):
        dist = os.path.join(self.tmpdir, "dist")
        created = self._create(dist_dir=dist,
                               launch_command="python server.py --root .")
        self.assertEqual(created["dist_dir"], dist)
        self.assertEqual(created["launch_command"],
                         "python server.py --root .")
        status, updated = _request(
            self.base + "/api/workspaces/" + created["id"], "PUT",
            {"dist_dir": "", "launch_command": ""})
        self.assertEqual(status, 200)
        self.assertEqual(updated["dist_dir"], "")
        self.assertEqual(updated["launch_command"], "")

    def test_post_relative_dist_dir_rejected(self):
        status, body = _request(self.base + "/api/workspaces", "POST",
                                {"name": "rel-dist",
                                 "workspace_directory": self.tmpdir,
                                 "data_dir": os.path.join(self.tmpdir, "d"),
                                 "dist_dir": "relative/dist",
                                 "port": 8100})
        self.assertEqual(status, 400)
        self.assertIn("absolute", body.get("error", ""))

    def test_post_quoted_launch_command_rejected(self):
        status, _ = _request(self.base + "/api/workspaces", "POST",
                             {"name": "quoted",
                              "workspace_directory": self.tmpdir,
                              "data_dir": os.path.join(self.tmpdir, "d"),
                              "launch_command": 'python "server.py"',
                              "port": 8100})
        self.assertEqual(status, 400)

    # -- drift check endpoints ---------------------------------------------------

    def test_drift_ok_for_a_declared_layout_that_exists(self):
        ws = os.path.join(self.tmpdir, "alpha")
        data = os.path.join(self.tmpdir, "alpha-data")
        os.makedirs(ws)
        os.makedirs(data)
        created = self._create(workspace_directory=ws, data_dir=data)
        status, report = _request(
            self.base + "/api/workspaces/" + created["id"] + "/drift")
        self.assertEqual(status, 200)
        self.assertEqual(report["verdict"], "ok")
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["workspace_id"], created["id"])

    def test_drift_reports_missing_declared_paths(self):
        created = self._create()  # directories never created on disk
        status, report = _request(
            self.base + "/api/workspaces/" + created["id"] + "/drift")
        self.assertEqual(status, 200)  # drift is a payload, not an error
        self.assertEqual(report["verdict"], "drift")
        joined = " ".join(report["findings"])
        self.assertIn("workspace_directory", joined)
        self.assertIn("data_dir", joined)

    def test_drift_unchecked_for_unset_optional_fields(self):
        ws = os.path.join(self.tmpdir, "alpha")
        data = os.path.join(self.tmpdir, "alpha-data")
        os.makedirs(ws)
        os.makedirs(data)
        created = self._create(workspace_directory=ws, data_dir=data,
                               dist_dir="", launch_command="")
        status, report = _request(
            self.base + "/api/workspaces/" + created["id"] + "/drift")
        self.assertEqual(status, 200)
        self.assertEqual(report["verdict"], "ok")

    def test_drift_for_unknown_id_returns_404(self):
        status, _ = _request(
            self.base + "/api/workspaces/" + UNKNOWN_ID + "/drift")
        self.assertEqual(status, 404)

    def test_aggregate_drift_covers_every_entry(self):
        ws = os.path.join(self.tmpdir, "alpha")
        data = os.path.join(self.tmpdir, "alpha-data")
        os.makedirs(ws)
        os.makedirs(data)
        ok_entry = self._create(workspace_directory=ws, data_dir=data)
        self._create(name="beta",
                     workspace_directory=os.path.join(self.tmpdir, "beta"),
                     data_dir=os.path.join(self.tmpdir, "beta-data"))
        status, report = _request(self.base + "/api/workspaces/drift")
        self.assertEqual(status, 200)
        self.assertEqual(report["verdict"], "drift")  # beta's paths absent
        self.assertEqual(report["checked"], 2)
        by_id = {entry["workspace_id"]: entry for entry in report["entries"]}
        self.assertEqual(by_id[ok_entry["id"]]["verdict"], "ok")
        drifted = [e for e in report["entries"]
                   if e["workspace_id"] != ok_entry["id"]]
        self.assertEqual(len(drifted), 1)
        self.assertEqual(drifted[0]["verdict"], "drift")
        self.assertEqual(drifted[0]["name"], "beta")

    def test_aggregate_drift_ok_on_an_empty_registry(self):
        status, report = _request(self.base + "/api/workspaces/drift")
        self.assertEqual(status, 200)
        self.assertEqual(report["verdict"], "ok")
        self.assertEqual(report["checked"], 0)
        self.assertEqual(report["entries"], [])

    def test_worktree_root_set_and_disabled(self):
        created = self._create(worktree_root=os.path.join(self.tmpdir, "wt"))
        self.assertEqual(created["worktree_root"],
                         os.path.join(self.tmpdir, "wt"))
        status, disabled = _request(
            self.base + "/api/workspaces/" + created["id"], "PUT",
            {"worktree_root": ""})
        self.assertEqual(status, 200)
        self.assertEqual(disabled["worktree_root"], "")

    # -- validation: 400s ------------------------------------------------------

    def test_post_missing_name_rejected(self):
        status, body = _request(self.base + "/api/workspaces", "POST",
                                {"workspace_directory": self.tmpdir,
                                 "data_dir": os.path.join(self.tmpdir, "d"),
                                 "port": 8100})
        self.assertEqual(status, 400)
        self.assertIn("name", body.get("error", ""))

    def test_post_relative_paths_rejected(self):
        status, body = _request(self.base + "/api/workspaces", "POST",
                                {"name": "rel",
                                 "workspace_directory": "relative/dir",
                                 "data_dir": os.path.join(self.tmpdir, "d"),
                                 "port": 8100})
        self.assertEqual(status, 400)
        self.assertIn("absolute", body.get("error", ""))
        status, body = _request(self.base + "/api/workspaces", "POST",
                                {"name": "rel",
                                 "workspace_directory": self.tmpdir,
                                 "data_dir": "relative/data",
                                 "port": 8100})
        self.assertEqual(status, 400)
        self.assertIn("absolute", body.get("error", ""))

    def test_post_bad_port_rejected(self):
        for bad in (0, 65536, "8100"):
            with self.subTest(port=bad):
                status, _ = _request(self.base + "/api/workspaces", "POST",
                                     {"name": "p%s" % bad,
                                      "workspace_directory": self.tmpdir,
                                      "data_dir": os.path.join(self.tmpdir,
                                                               "d%s" % bad),
                                      "port": bad})
                self.assertEqual(status, 400)

    def test_put_unknown_field_rejected(self):
        created = self._create()
        status, body = _request(
            self.base + "/api/workspaces/" + created["id"], "PUT",
            {"port": 8200, "id": "deadbeef"})
        self.assertEqual(status, 400)
        self.assertIn("Unknown field", body.get("error", ""))

    def test_post_unknown_field_rejected(self):
        status, body = _request(self.base + "/api/workspaces", "POST",
                                {"name": "x",
                                 "workspace_directory": self.tmpdir,
                                 "data_dir": os.path.join(self.tmpdir, "d"),
                                 "port": 8100, "created": 1.0})
        self.assertEqual(status, 400)
        self.assertIn("Unknown field", body.get("error", ""))

    def test_malformed_json_rejected(self):
        req = urllib.request.Request(
            self.base + "/api/workspaces", data=b"{not json", method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                self.fail("expected HTTPError, got %d" % resp.status)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 400)

    def test_put_relative_path_rejected(self):
        created = self._create()
        status, body = _request(
            self.base + "/api/workspaces/" + created["id"], "PUT",
            {"data_dir": "relative/data"})
        self.assertEqual(status, 400)
        self.assertIn("absolute", body.get("error", ""))

    # -- validation: 409s -------------------------------------------------------

    def test_duplicate_name_rejected(self):
        self._create()
        status, body = _request(self.base + "/api/workspaces", "POST",
                                {"name": "ALPHA",
                                 "workspace_directory":
                                     os.path.join(self.tmpdir, "other"),
                                 "data_dir": os.path.join(self.tmpdir,
                                                          "other-data"),
                                 "port": 8101})
        self.assertEqual(status, 409)
        self.assertIn("error", body)

    def test_duplicate_data_dir_rejected(self):
        self._create()
        status, _ = _request(self.base + "/api/workspaces", "POST",
                             {"name": "beta",
                              "workspace_directory":
                                  os.path.join(self.tmpdir, "other"),
                              "data_dir": os.path.join(self.tmpdir,
                                                       "alpha-data"),
                              "port": 8101})
        self.assertEqual(status, 409)

    def test_update_into_existing_name_rejected(self):
        self._create()
        other = self._create(name="beta",
                             workspace_directory=os.path.join(self.tmpdir,
                                                              "beta"),
                             data_dir=os.path.join(self.tmpdir, "beta-data"),
                             port=8101)
        status, _ = _request(
            self.base + "/api/workspaces/" + other["id"], "PUT",
            {"name": "alpha"})
        self.assertEqual(status, 409)

    # -- 404s ------------------------------------------------------------------

    def test_get_unknown_id_returns_404(self):
        status, _ = _request(self.base + "/api/workspaces/" + UNKNOWN_ID)
        self.assertEqual(status, 404)

    def test_malformed_id_returns_404(self):
        status, _ = _request(self.base + "/api/workspaces/not-an-id")
        self.assertEqual(status, 404)

    def test_put_and_delete_unknown_id_return_404(self):
        status, _ = _request(self.base + "/api/workspaces/" + UNKNOWN_ID,
                             "PUT", {"port": 8200})
        self.assertEqual(status, 404)
        status, _ = _request(self.base + "/api/workspaces/" + UNKNOWN_ID,
                             "DELETE")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
