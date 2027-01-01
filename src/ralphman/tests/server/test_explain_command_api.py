#!/usr/bin/env python3
"""Endpoint tests for the explain-command routes over real HTTP.

Covers ``POST /api/chats/<id>/explain-command``: the 200 shape,
run_command resolution (the command text reaches the model prompt), the
400/404/502 error mapping, the empty-explanation 502, and the output
truncation bound — plus the generic sibling ``POST /api/explain-command``
(the loop log surfaces' literal ``{"command", "result"?}`` body): the
200 shape, the prompt contents, the 400 mapping, the 502 + log record,
and the empty-explanation 502. Follows the ``test_tool_icons_api.py`` harness: a
real ``ThreadingHTTPServer`` over ``RalphManHandler`` with a sandboxed
data dir; the fake model call rides the route module's
``_test_chat_fn`` seam, so no network is touched.

Run with:  python -m unittest ralphman.tests.server.test_explain_command_api -v
"""

import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared import chat_store_guard, network_guard


def setUpModule():
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

from ralphman.tests.server_helpers import (
    TEST_POLL_INTERVAL,
    paths,
    server,
)
from ralphman.chat_api import explain_command as explain_command_module
from ralphman.tests.db_template import PathsTemplateMixin
from ralphman.tests.paths_snapshot import (
    snapshot_paths,
    restore_paths,
)


def _tool_calls(command: str, call_id: str = "call-1") -> list:
    return [{"id": call_id, "type": "function",
             "function": {"name": "run_command",
                          "arguments": json.dumps({"command": command})}}]


class FakeModelCall:
    """Records one call and replies with a canned explanation."""

    def __init__(self, content: str = "It lists the directory contents."):
        self.calls = []
        self.content = content

    def __call__(self, base_url, api_key, model, messages,
                 tools=None, **kwargs):
        self.calls.append({
            "messages": messages,
            "tools": tools,
            "kwargs": kwargs,
        })
        return {"content": self.content}


class ExplainCommandApiTest(PathsTemplateMixin, unittest.TestCase):
    """``POST /api/chats/<id>/explain-command`` over real HTTP."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._saved = snapshot_paths()
        cls.tmpdir = tempfile.mkdtemp()
        # Sandbox through the shared template helper (runs
        # ``paths.configure`` over a copy of the pre-migrated board
        # template) before the server boots, like test_tool_icons_api.py.
        cls._configured_by = ExplainCommandApiTest()
        cls._configured_by._board_copy_dir = tempfile.mkdtemp(
            prefix="test-", dir=cls._template_tmpdir)
        cls._configured_by._board_copy_path = os.path.join(
            cls._configured_by._board_copy_dir, "board.db")
        shutil.copyfile(cls._template_path,
                        cls._configured_by._board_copy_path)
        cls._configured_by.configure_paths(
            paths,
            root=cls.tmpdir,
            instance="alpha",
            data_dir=os.path.join(cls.tmpdir, "data"))
        cls.httpd = server.RalphManServer(
            ("127.0.0.1", 0), server.RalphManHandler)
        cls.httpd.bound_host, cls.httpd.bound_port = \
            cls.httpd.server_address
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        if paths.chat_store is not None:
            paths.chat_store.close()
        restore_paths(cls._saved)
        shutil.rmtree(cls._configured_by._board_copy_dir,
                      ignore_errors=True)
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self):
        super().setUp()
        store = paths.get_chat_store()
        self.chat = store.create_chat()
        self.chat_id = self.chat["id"]
        self._orig_seam = explain_command_module._test_chat_fn
        explain_command_module._test_chat_fn = None

    def tearDown(self):
        explain_command_module._test_chat_fn = self._orig_seam
        super().tearDown()

    def _post(self, chat_id: str, tool_call_id):
        body = json.dumps({"tool_call_id": tool_call_id}).encode("utf-8")
        request = urllib.request.Request(
            self.base + "/api/chats/%s/explain-command" % chat_id,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(request) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # Read the body inside a with-block so the error response
            # (a file object) is closed; unclosed HTTPError objects leak
            # a tempfile (ResourceWarning).
            with exc:
                return exc.code, json.loads(exc.read().decode("utf-8"))

    def _seed_transcript(self, output: str = "file-a\nfile-b\n"):
        store = paths.get_chat_store()
        store.add_message(self.chat_id, "user", "list the files")
        store.add_message(self.chat_id, "assistant", "",
                          tool_calls=_tool_calls("ls -la"))
        store.add_message(self.chat_id, "tool", output,
                          tool_call_id="call-1")

    def test_explain_shape_and_run_command_resolution(self):
        self._seed_transcript()
        fake = FakeModelCall()
        explain_command_module._test_chat_fn = fake
        status, payload = self._post(self.chat_id, "call-1")
        self.assertEqual(status, 200)
        self.assertEqual(set(payload), {"explanation"})
        self.assertEqual(payload["explanation"],
                         "It lists the directory contents.")
        # The command text and the tool output reach the prompt.
        self.assertEqual(len(fake.calls), 1)
        prompt = fake.calls[0]["messages"][0]["content"]
        self.assertIn("ls -la", prompt)
        self.assertIn("file-a\nfile-b", prompt)
        # One-shot call conventions: no tools, bounded max_tokens.
        self.assertEqual(fake.calls[0]["tools"], [])
        self.assertEqual(
            fake.calls[0]["kwargs"]["max_tokens"],
            explain_command_module.EXPLAIN_MAX_TOKENS)
        # The transcript is untouched: no explanation was persisted.
        store = paths.get_chat_store()
        roles = [m["role"] for m in store.list_messages(self.chat_id)]
        self.assertEqual(roles, ["user", "assistant", "tool"])

    def test_prompt_contract_bulleted_breakdown(self):
        # The prompt specifies the two-part contract: a bullet-point
        # breakdown of the command plus an OPTIONAL short summary of the
        # result — no longer a single paragraph.
        self._seed_transcript()
        fake = FakeModelCall()
        explain_command_module._test_chat_fn = fake
        status, payload = self._post(self.chat_id, "call-1")
        self.assertEqual(status, 200)
        prompt = fake.calls[0]["messages"][0]["content"]
        lowered = prompt.lower()
        self.assertIn("bullet", lowered)
        self.assertIn("breakdown", lowered)
        self.assertIn("summary", lowered)
        self.assertIn("optional", lowered)
        self.assertIn("omit", lowered)
        self.assertNotIn("one short paragraph", lowered)
        self.assertIn("do not repeat the output verbatim", lowered)

    def test_missing_tool_result_explains_command_alone(self):
        store = paths.get_chat_store()
        store.add_message(self.chat_id, "assistant", "",
                          tool_calls=_tool_calls("git status"))
        fake = FakeModelCall()
        explain_command_module._test_chat_fn = fake
        status, payload = self._post(self.chat_id, "call-1")
        self.assertEqual(status, 200)
        self.assertTrue(payload["explanation"])
        prompt = fake.calls[0]["messages"][0]["content"]
        self.assertIn("git status", prompt)
        self.assertIn("unavailable", prompt)

    def test_output_truncated_to_bound(self):
        self._seed_transcript(output="x" * 10000)
        fake = FakeModelCall()
        explain_command_module._test_chat_fn = fake
        status, payload = self._post(self.chat_id, "call-1")
        self.assertEqual(status, 200)
        self.assertTrue(payload["explanation"])
        prompt = fake.calls[0]["messages"][0]["content"]
        self.assertIn("x" * explain_command_module.MAX_OUTPUT_CHARS, prompt)
        self.assertNotIn("x" * (explain_command_module.MAX_OUTPUT_CHARS + 1),
                         prompt)
        self.assertIn("[truncated]", prompt)

    def test_non_run_command_call_is_400(self):
        store = paths.get_chat_store()
        store.add_message(self.chat_id, "assistant", "", tool_calls=[
            {"id": "call-9", "type": "function",
             "function": {"name": "read_file", "arguments": "{}"}},
        ])
        status, payload = self._post(self.chat_id, "call-9")
        self.assertEqual(status, 400)
        self.assertIn("read_file", payload["error"])

    def test_unknown_tool_call_id_is_400(self):
        status, payload = self._post(self.chat_id, "nope")
        self.assertEqual(status, 400)
        self.assertIn("nope", payload["error"])

    def test_unknown_chat_is_404(self):
        status, payload = self._post("chat-does-not-exist", "call-1")
        self.assertEqual(status, 404)
        self.assertIn("error", payload)

    def test_provider_failure_is_502_with_log_record(self):
        self._seed_transcript()

        def failing_chat_fn(*args, **kwargs):
            raise RuntimeError("provider exploded")

        explain_command_module._test_chat_fn = failing_chat_fn
        records = []

        class _Collector(logging.Handler):
            def emit(self, record):
                records.append(record)

        logger_obj = logging.getLogger("ralphman.chat-api")
        collector = _Collector()
        logger_obj.addHandler(collector)
        try:
            status, payload = self._post(self.chat_id, "call-1")
        finally:
            logger_obj.removeHandler(collector)
        self.assertEqual(status, 502)
        self.assertIn("provider exploded", payload["error"])
        self.assertTrue(any("explain-command failed" in r.getMessage()
                            and self.chat_id in r.getMessage()
                            and "call-1" in r.getMessage()
                            for r in records),
                        "expected a failure log naming chat and tool call")

    def test_empty_model_reply_is_502(self):
        self._seed_transcript()
        explain_command_module._test_chat_fn = FakeModelCall(content="  ")
        status, payload = self._post(self.chat_id, "call-1")
        self.assertEqual(status, 502)
        self.assertTrue(payload["error"])


class ExplainCommandGenericApiTest(PathsTemplateMixin, unittest.TestCase):
    """``POST /api/explain-command`` over real HTTP.

    The loop log surfaces (runs view, subagents dialog) have no chat id
    and no tool call id to resolve, so the generic route takes the
    literal ``{"command": ..., "result": ...}`` pair and resolves to the
    same one-shot helper as the chat-scoped route.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._saved = snapshot_paths()
        cls.tmpdir = tempfile.mkdtemp()
        # Sandbox through the shared template helper before the server
        # boots, exactly like ExplainCommandApiTest.
        cls._configured_by = ExplainCommandGenericApiTest()
        cls._configured_by._board_copy_dir = tempfile.mkdtemp(
            prefix="test-", dir=cls._template_tmpdir)
        cls._configured_by._board_copy_path = os.path.join(
            cls._configured_by._board_copy_dir, "board.db")
        shutil.copyfile(cls._template_path,
                        cls._configured_by._board_copy_path)
        cls._configured_by.configure_paths(
            paths,
            root=cls.tmpdir,
            instance="alpha",
            data_dir=os.path.join(cls.tmpdir, "data"))
        cls.httpd = server.RalphManServer(
            ("127.0.0.1", 0), server.RalphManHandler)
        cls.httpd.bound_host, cls.httpd.bound_port = \
            cls.httpd.server_address
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        if paths.chat_store is not None:
            paths.chat_store.close()
        restore_paths(cls._saved)
        shutil.rmtree(cls._configured_by._board_copy_dir,
                      ignore_errors=True)
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self._orig_seam = explain_command_module._test_chat_fn
        explain_command_module._test_chat_fn = None

    def tearDown(self):
        explain_command_module._test_chat_fn = self._orig_seam
        super().tearDown()

    def _post(self, body):
        request = urllib.request.Request(
            self.base + "/api/explain-command",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(request) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # Read the body inside a with-block so the error response
            # (a file object) is closed; unclosed HTTPError objects leak
            # a tempfile (ResourceWarning).
            with exc:
                return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_generic_shape_and_prompt_contents(self):
        fake = FakeModelCall()
        explain_command_module._test_chat_fn = fake
        status, payload = self._post(
            {"command": "ls -la", "result": "file-a\nfile-b\n"})
        self.assertEqual(status, 200)
        self.assertEqual(set(payload), {"explanation"})
        self.assertEqual(payload["explanation"],
                         "It lists the directory contents.")
        # The command text and the result reach the prompt.
        self.assertEqual(len(fake.calls), 1)
        prompt = fake.calls[0]["messages"][0]["content"]
        self.assertIn("ls -la", prompt)
        self.assertIn("file-a\nfile-b", prompt)
        # One-shot call conventions: no tools, bounded max_tokens.
        self.assertEqual(fake.calls[0]["tools"], [])
        self.assertEqual(
            fake.calls[0]["kwargs"]["max_tokens"],
            explain_command_module.EXPLAIN_MAX_TOKENS)

    def test_prompt_contract_bulleted_breakdown(self):
        # Same two-part prompt contract on the generic route: bullet
        # breakdown + optional summary, never a single paragraph.
        fake = FakeModelCall()
        explain_command_module._test_chat_fn = fake
        status, payload = self._post(
            {"command": "ls -la", "result": "file-a\nfile-b\n"})
        self.assertEqual(status, 200)
        prompt = fake.calls[0]["messages"][0]["content"]
        lowered = prompt.lower()
        self.assertIn("bullet", lowered)
        self.assertIn("breakdown", lowered)
        self.assertIn("summary", lowered)
        self.assertIn("optional", lowered)
        self.assertIn("omit", lowered)
        self.assertNotIn("one short paragraph", lowered)
        self.assertIn("do not repeat the output verbatim", lowered)

    def test_missing_result_explains_command_alone(self):
        fake = FakeModelCall()
        explain_command_module._test_chat_fn = fake
        status, payload = self._post({"command": "git status"})
        self.assertEqual(status, 200)
        self.assertTrue(payload["explanation"])
        prompt = fake.calls[0]["messages"][0]["content"]
        self.assertIn("git status", prompt)
        self.assertIn("unavailable", prompt)

    def test_result_truncated_to_bound(self):
        fake = FakeModelCall()
        explain_command_module._test_chat_fn = fake
        status, payload = self._post(
            {"command": "ls", "result": "x" * 10000})
        self.assertEqual(status, 200)
        prompt = fake.calls[0]["messages"][0]["content"]
        self.assertIn("x" * explain_command_module.MAX_OUTPUT_CHARS, prompt)
        self.assertNotIn("x" * (explain_command_module.MAX_OUTPUT_CHARS + 1),
                         prompt)
        self.assertIn("[truncated]", prompt)

    def test_missing_command_is_400(self):
        for body in ({}, {"command": ""}, {"command": "  "},
                     {"command": 5}, {"result": "x"}):
            status, payload = self._post(body)
            self.assertEqual(status, 400, body)
            self.assertIn("command", payload["error"])

    def test_non_string_result_is_400(self):
        status, payload = self._post(
            {"command": "ls", "result": 42})
        self.assertEqual(status, 400)
        self.assertIn("result", payload["error"])

    def test_provider_failure_is_502_with_log_record(self):
        def failing_chat_fn(*args, **kwargs):
            raise RuntimeError("provider exploded")

        explain_command_module._test_chat_fn = failing_chat_fn
        records = []

        class _Collector(logging.Handler):
            def emit(self, record):
                records.append(record)

        logger_obj = logging.getLogger("ralphman.chat-api")
        collector = _Collector()
        logger_obj.addHandler(collector)
        try:
            status, payload = self._post(
                {"command": "ls", "result": "out"})
        finally:
            logger_obj.removeHandler(collector)
        self.assertEqual(status, 502)
        self.assertIn("provider exploded", payload["error"])
        self.assertTrue(any("explain-command failed" in r.getMessage()
                            for r in records),
                        "expected a failure log for the generic route")

    def test_empty_model_reply_is_502(self):
        explain_command_module._test_chat_fn = FakeModelCall(content="  ")
        status, payload = self._post({"command": "ls"})
        self.assertEqual(status, 502)
        self.assertTrue(payload["error"])


if __name__ == "__main__":
    unittest.main()
