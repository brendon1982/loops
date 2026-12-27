"""Dispatch tests for the subagent tools.

Covers ``subagent_report`` (schema contract, validation errors, the
confirmation string) via the subagent registry, and
``subagent_transcript`` (the store-seam filters — tail/after/limit
plus role and tool-name — the truncation marker, and the
no-store-wired error) via the chat registry (the transcript reader is
chat-only: the parent that spawned a run reads it).
"""

import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

import tools.subagent.transcript as transcript_module
from tools.chat_support.chat_registry import execute_tool as chat_execute_tool
from tools.chat_support.subagent_registry import TOOLS, execute_tool
from tools.support.tools_helpers import detect_test_shell


class FakeTranscriptStore:
    """An in-memory ``run_transcripts(run_id)`` stand-in."""

    def __init__(self, rows_by_run=None):
        self.rows_by_run = rows_by_run or {}
        self.requested = []

    def __call__(self, run_id):
        self.requested.append(run_id)
        return list(self.rows_by_run.get(run_id, []))


def _rows(count=5):
    """A deterministic seq-ordered fake transcript."""
    return [
        {"seq": i + 1, "role": "assistant" if i % 2 == 0 else "user",
         "content": "row %d" % (i + 1),
         "created": 1700000000 + i}
        for i in range(count)
    ]


class SubagentReportTests(unittest.TestCase):
    """``subagent_report`` validates and confirms."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.shell, self.kind = detect_test_shell()

    def tearDown(self):
        self.temp.cleanup()

    def execute(self, arguments):
        return execute_tool(
            "subagent_report", arguments,
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000)

    def test_spec_contract(self):
        spec = next(s["function"] for s in TOOLS
                    if s["function"]["name"] == "subagent_report")
        self.assertEqual(spec["parameters"]["required"], ["summary"])
        status = spec["parameters"]["properties"]["status"]
        self.assertEqual(status["enum"],
                         ["complete", "failed", "blocked"])
        self.assertEqual(
            spec["parameters"]["properties"]["files_touched"]["type"],
            "array")
        self.assertFalse(spec["parameters"]["additionalProperties"])

    def test_description_states_required_final_act(self):
        spec = next(s["function"] for s in TOOLS
                    if s["function"]["name"] == "subagent_report")
        self.assertIn("REQUIRED final act", spec["description"])
        self.assertIn("treated as failed", spec["description"])

    def test_minimal_report_confirms(self):
        outcome = self.execute({"summary": "did the thing"})
        self.assertIn("subagent_report recorded", outcome.result)
        self.assertIn("status=unspecified", outcome.result)
        self.assertIn("did the thing", outcome.result)

    def test_full_report_confirms(self):
        outcome = self.execute({
            "status": "complete", "summary": "s",
            "files_touched": ["a.py"], "test_results": "green",
            "open_questions": ["why?"]})
        self.assertIn("status=complete", outcome.result)

    def test_missing_summary_is_error(self):
        outcome = self.execute({})
        self.assertIn("error: summary is required", outcome.result)

    def test_bad_status_is_error(self):
        outcome = self.execute({"summary": "s", "status": "sorta"})
        self.assertIn("error: status must be one of", outcome.result)

    def test_bad_field_types_are_errors(self):
        for arguments, expected in (
            ({"summary": "s", "files_touched": "a.py"},
             "files_touched must be an array"),
            ({"summary": "s", "open_questions": "q"},
             "open_questions must be an array"),
            ({"summary": "s", "test_results": 7},
             "test_results must be a string"),
        ):
            with self.subTest(arguments=arguments):
                outcome = self.execute(arguments)
                self.assertIn("error: %s" % expected, outcome.result)


class SubagentTranscriptTests(unittest.TestCase):
    """``subagent_transcript`` filters through the store seam
    (dispatched via the chat registry — the tool is chat-only)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.shell, self.kind = detect_test_shell()
        self.store = FakeTranscriptStore({"run-1": _rows()})
        self._saved = transcript_module.run_transcripts
        transcript_module.run_transcripts = self.store

    def tearDown(self):
        transcript_module.run_transcripts = self._saved
        self.temp.cleanup()

    def execute(self, arguments):
        return chat_execute_tool(
            "subagent_transcript", arguments,
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000)

    def test_missing_run_id_is_error(self):
        outcome = self.execute({})
        self.assertIn("error: run_id is required", outcome.result)

    def test_default_view_is_seq_ordered(self):
        outcome = self.execute({"run_id": "run-1"})
        self.assertIn("transcript for run run-1", outcome.result)
        self.assertIn("5 matching, showing 5", outcome.result)
        seqs = [line.split("seq=")[1].split(" ")[0]
                for line in outcome.result.splitlines()
                if line.strip().startswith("- seq=")]
        self.assertEqual(seqs, ["1", "2", "3", "4", "5"])

    def test_after_filter(self):
        outcome = self.execute({"run_id": "run-1", "after": 3})
        self.assertIn("2 matching, showing 2", outcome.result)
        self.assertNotIn("seq=3 ", outcome.result)

    def test_limit_adds_truncation_marker(self):
        outcome = self.execute({"run_id": "run-1", "limit": 2})
        self.assertIn("showing 2", outcome.result)
        self.assertIn("... 3 more row(s) not shown (limit=2)",
                      outcome.result)

    def test_tail_selects_newest_oldest_first_rendering(self):
        outcome = self.execute({"run_id": "run-1", "tail": True,
                                "limit": 2})
        self.assertIn("... 3 older row(s) not shown (tail, limit=2)",
                      outcome.result)
        body = [line for line in outcome.result.splitlines()
                if line.strip().startswith("- seq=")]
        self.assertIn("seq=4", body[0])
        self.assertIn("seq=5", body[1])

    def test_tail_with_after_is_error(self):
        outcome = self.execute({"run_id": "run-1", "tail": True,
                                "after": 1})
        self.assertIn("error: tail cannot be combined with after",
                      outcome.result)

    def test_role_and_tool_filters(self):
        rows = _rows(4)
        rows[1]["role"] = "tool"
        rows[1]["name"] = "run_command"
        self.store.rows_by_run["run-2"] = rows
        outcome = self.execute({"run_id": "run-2", "role": "tool"})
        self.assertIn("name=run_command", outcome.result)
        outcome = self.execute({"run_id": "run-2",
                                "tool_name": "run_command"})
        self.assertIn("1 matching", outcome.result)

    def test_bad_role_is_error(self):
        outcome = self.execute({"run_id": "run-1", "role": "system"})
        self.assertIn("error: role must be one of", outcome.result)

    def test_store_error_degrades_to_error_string(self):
        def boom(run_id):
            raise RuntimeError("store down")

        transcript_module.run_transcripts = boom
        outcome = self.execute({"run_id": "run-1"})
        self.assertIn("error: RuntimeError: store down", outcome.result)

    def test_no_store_wired_reports_error(self):
        transcript_module.run_transcripts = None
        outcome = self.execute({"run_id": "run-1"})
        self.assertIn("error: no transcript store is wired",
                      outcome.result)


class TranscriptStoreResolutionTests(unittest.TestCase):
    """The default binding resolves the CONFIGURED ``paths`` module.

    Regression pin for the twin hazard: ``from ralphman import paths``
    grabs a distinct, unconfigured module object whose ``chat_store``
    slot is always ``None`` — against a configured server that reports
    "no store wired" while the rows are right there. The binding must
    read the plain name (the module the server configured, the same way
    ``chat_api`` does).
    """

    def setUp(self):
        self._saved = sys.modules.get("paths")
        self._twin_saved = sys.modules.get("ralphman.paths")

    def tearDown(self):
        for name, module in (("paths", self._saved),
                             ("ralphman.paths", self._twin_saved)):
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module

    def test_configured_plain_paths_module_is_consulted(self):
        class ConfiguredStore:
            """A ``list_subagent_messages``-shaped stand-in."""

            def list_subagent_messages(self, run_id):
                return [{"seq": row["seq"], "role": row["role"],
                         "content": row["content"],
                         "created": row["created"]}
                        for row in _rows(2)]

        fake = types.ModuleType("paths")
        fake.chat_store = ConfiguredStore()
        sys.modules["paths"] = fake
        sys.modules.pop("ralphman.paths", None)
        rows = transcript_module._default_run_transcripts("run-1")
        self.assertEqual([row["seq"] for row in rows], [1, 2])

    def test_unconfigured_twin_reports_no_store(self):
        # The twin flavour IS reachable but unconfigured: the binding
        # must report no store (None) rather than fail or raise.
        twin = types.ModuleType("ralphman.paths")
        twin.chat_store = None
        sys.modules.pop("paths", None)
        sys.modules["ralphman.paths"] = twin
        rows = transcript_module._default_run_transcripts("run-1")
        self.assertIsNone(rows)

    def test_no_paths_module_at_all_reports_no_store(self):
        sys.modules.pop("paths", None)
        sys.modules.pop("ralphman.paths", None)
        rows = transcript_module._default_run_transcripts("run-1")
        self.assertIsNone(rows)


if __name__ == "__main__":
    unittest.main()
