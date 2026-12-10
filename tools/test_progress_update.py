"""Unit tests for the `progress_update` tool and the v2 loop registry.

Run with:  python -m unittest tools.test_progress_update -v
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.loop_registry import TOOLS as V1_TOOLS
from tools.loop_registry import execute_tool as v1_execute_tool
from tools.loop_registry_v2 import TOOLS as V2_TOOLS
from tools.loop_registry_v2 import execute_tool as v2_execute_tool
from tools.loop_registry_v2 import tool_metadata as v2_tool_metadata
from tools.progress_update import TOOL_NAME, TOOL_SPEC, progress_update


class Record:
    """A minimal in-memory progress record with read/write callables."""

    def __init__(self, text: str = "") -> None:
        self.text = text
        self.writes: list[str] = []

    def read(self) -> str:
        return self.text

    def write(self, text: str) -> None:
        self.text = text
        self.writes.append(text)


class AppendModeTests(unittest.TestCase):
    def test_append_to_empty(self):
        record = Record()
        result = progress_update({"content": "## Iteration 1"},
                                 record.read, record.write)
        self.assertEqual(result, "progress appended (14 characters)")
        self.assertEqual(record.text, "## Iteration 1\n")

    def test_append_defaults_to_append_mode(self):
        record = Record("first\n")
        progress_update({"content": "second"}, record.read, record.write)
        self.assertEqual(record.text, "first\n\nsecond\n")

    def test_append_blank_content_rejected(self):
        record = Record()
        result = progress_update({"content": "   "},
                                 record.read, record.write)
        self.assertIn("error", result)
        self.assertEqual(record.writes, [])

    def test_append_oversize_content_rejected(self):
        record = Record()
        result = progress_update({"content": "x" * 200},
                                 record.read, record.write,
                                 max_write_size=100)
        self.assertIn("exceeds", result)
        self.assertEqual(record.writes, [])


class ReplaceContentTests(unittest.TestCase):
    def test_replace_wholesale(self):
        record = Record("old text")
        result = progress_update({"mode": "replace", "content": "new text"},
                                 record.read, record.write)
        self.assertIn("progress replaced", result)
        self.assertEqual(record.text, "new text")

    def test_replace_without_content_or_edits_rejected(self):
        record = Record("old")
        result = progress_update({"mode": "replace"},
                                 record.read, record.write)
        self.assertIn("error", result)
        self.assertEqual(record.text, "old")

    def test_replace_oversize_content_rejected(self):
        record = Record("old")
        result = progress_update({"mode": "replace", "content": "x" * 200},
                                 record.read, record.write,
                                 max_write_size=100)
        self.assertIn("exceeds", result)
        self.assertEqual(record.writes, [])


class ReplaceHunksTests(unittest.TestCase):
    def test_single_hunk(self):
        record = Record("## Iteration 1\n\nold next step\n")
        result = progress_update(
            {"mode": "replace",
             "edits": [{"find": "old next step",
                        "replace": "new next step"}]},
            record.read, record.write)
        self.assertIn("1 edit(s) applied", result)
        self.assertEqual(record.text, "## Iteration 1\n\nnew next step\n")

    def test_multiple_hunks_in_order(self):
        record = Record("a\nb\nc\n")
        progress_update(
            {"mode": "replace",
             "edits": [{"find": "a", "replace": "A"},
                       {"find": "c", "replace": "C"}]},
            record.read, record.write)
        self.assertEqual(record.text, "A\nb\nC\n")

    def test_find_not_found_is_atomic(self):
        record = Record("hello\n")
        result = progress_update(
            {"mode": "replace",
             "edits": [{"find": "hello", "replace": "bye"},
                       {"find": "missing", "replace": "x"}]},
            record.read, record.write)
        self.assertIn("not found", result)
        self.assertEqual(record.writes, [])
        self.assertEqual(record.text, "hello\n")

    def test_find_matches_twice_is_atomic(self):
        record = Record("dup\ndup\n")
        result = progress_update(
            {"mode": "replace",
             "edits": [{"find": "dup", "replace": "unique"}]},
            record.read, record.write)
        self.assertIn("matches 2 times", result)
        self.assertEqual(record.writes, [])

    def test_too_many_hunks_rejected(self):
        record = Record("a\n")
        edits = [{"find": "a", "replace": "b"}] * 4
        result = progress_update({"mode": "replace", "edits": edits},
                                 record.read, record.write, max_hunks=3)
        self.assertIn("exceeds max_hunks", result)
        self.assertEqual(record.writes, [])

    def test_hunks_and_content_together_use_hunks(self):
        record = Record("old\n")
        progress_update(
            {"mode": "replace", "content": "ignored",
             "edits": [{"find": "old", "replace": "new"}]},
            record.read, record.write)
        self.assertEqual(record.text, "new\n")


class ReadModeTests(unittest.TestCase):
    def test_read_returns_full_text_and_count(self):
        record = Record("## Iteration 1\n\nDid the thing.\n")
        result = progress_update({"mode": "read"},
                                 record.read, record.write)
        self.assertIn("progress record: 31 characters total",
                      result)
        self.assertIn("Did the thing.", result)
        self.assertEqual(record.writes, [])

    def test_read_empty_record(self):
        record = Record()
        result = progress_update({"mode": "read"},
                                 record.read, record.write)
        self.assertIn("0 characters total", result)

    def test_read_under_cap_is_complete(self):
        record = Record("x" * 100)
        result = progress_update({"mode": "read"},
                                 record.read, record.write,
                                 max_read_size=1000)
        self.assertIn("x" * 100, result)
        self.assertNotIn("omitted", result)

    def test_read_over_cap_is_sectioned_with_continuation(self):
        # A record with sections of 500 characters each; the window
        # ends mid-section and snaps back to a ``## `` heading.
        sections = ["## Section %d\n\n%s\n" % (i, "y" * 480)
                    for i in range(10)]
        record = Record("".join(sections))
        result = progress_update({"mode": "read"},
                                 record.read, record.write,
                                 max_read_size=1200)
        self.assertIn("characters total", result)
        self.assertIn("offset=", result)
        self.assertIn("omitted", result)
        # The chunk starts at the record head and ends at a section
        # boundary (no sliced heading).
        chunk = result.split("\n\n", 1)[1]
        self.assertTrue(chunk.startswith("## Section 0"))
        self.assertNotIn("## Sectio\n", chunk)

    def test_read_offset_pages_through_the_record(self):
        sections = ["## Section %d\n\n%s\n" % (i, "y" * 480)
                    for i in range(10)]
        record = Record("".join(sections))
        # Page through the record until the continuation marker is gone.
        offset = 0
        seen = ""
        for _ in range(20):
            page = progress_update({"mode": "read", "offset": offset},
                                   record.read, record.write,
                                   max_read_size=1200)
            seen += page
            if "offset=" not in page:
                break
            offset = int(page.split("offset=")[1].split(" ")[0])
        # Paging covers the whole record: the last section is reachable
        # and the final page carries no continuation marker.
        self.assertIn("## Section 9", seen)
        self.assertNotIn("offset=", page)

    def test_read_offset_past_end(self):
        record = Record("short")
        result = progress_update({"mode": "read", "offset": 100},
                                 record.read, record.write)
        self.assertIn("past the end", result)

    def test_read_invalid_offset(self):
        record = Record("x")
        for bad in (-1, 1.5, "3", True):
            result = progress_update({"mode": "read", "offset": bad},
                                     record.read, record.write)
            self.assertIn("error", result)

    def test_read_invalid_max_read_size(self):
        record = Record("x")
        result = progress_update({"mode": "read"},
                                 record.read, record.write,
                                 max_read_size=0)
        self.assertIn("error", result)


class ValidationTests(unittest.TestCase):
    def test_invalid_mode(self):
        record = Record()
        result = progress_update({"mode": "delete", "content": "x"},
                                 record.read, record.write)
        self.assertIn("error", result)
        self.assertEqual(record.writes, [])

    def test_non_string_content(self):
        record = Record()
        result = progress_update({"content": 42},
                                 record.read, record.write)
        self.assertIn("error", result)

    def test_empty_edits_list(self):
        record = Record()
        result = progress_update({"mode": "replace", "edits": []},
                                 record.read, record.write)
        self.assertIn("error", result)

    def test_hunk_missing_fields(self):
        record = Record("a\n")
        result = progress_update(
            {"mode": "replace", "edits": [{"find": "a"}]},
            record.read, record.write)
        self.assertIn("error", result)


class RegistryIsolationTests(unittest.TestCase):
    def test_v1_registry_does_not_offer_progress_update(self):
        names = {spec["function"]["name"] for spec in V1_TOOLS}
        self.assertNotIn(TOOL_NAME, names)

    def test_v2_registry_offers_progress_update(self):
        names = {spec["function"]["name"] for spec in V2_TOOLS}
        self.assertIn(TOOL_NAME, names)
        for core in ("run_command", "read_file", "write_file", "edit_file"):
            self.assertIn(core, names)

    def test_v1_dispatch_rejects_progress_update(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v1_execute_tool(
                TOOL_NAME, {"content": "x"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
            )
        self.assertIn("unknown tool", outcome.result)

    def test_v2_dispatch_without_store_reports_error(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v2_execute_tool(
                TOOL_NAME, {"content": "x"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
            )
        self.assertIn("not available", outcome.result)

    def test_v2_dispatch_with_store_wires_read_write(self):
        import tempfile
        record = Record("first\n")
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v2_execute_tool(
                TOOL_NAME, {"content": "second"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
                progress_read=record.read, progress_write=record.write,
            )
        self.assertIn("progress appended", outcome.result)
        self.assertEqual(record.text, "first\n\nsecond\n")

    def test_v2_metadata_labels_progress_update(self):
        metadata = v2_tool_metadata(TOOL_NAME, {"mode": "replace"})
        self.assertEqual(metadata["label"], "progress_update (mode=replace)")
        self.assertEqual(metadata["mode"], "replace")

    def test_tool_spec_shape(self):
        self.assertEqual(TOOL_SPEC["function"]["name"], TOOL_NAME)
        properties = TOOL_SPEC["function"]["parameters"]["properties"]
        self.assertEqual(set(properties),
                         {"mode", "content", "edits", "offset"})


class IntentExemptionTests(unittest.TestCase):
    def test_operation_key_is_none_for_progress_update(self):
        from tools.intent import operation_key
        self.assertIsNone(
            operation_key(TOOL_NAME, {"content": "same", "mode": "append"}))


if __name__ == "__main__":
    unittest.main()
