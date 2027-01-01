"""Unit tests for the `progress_update` tool and the v2 loop registry.

Run with:  python -m unittest tools.feature_board.test_progress_update -v
"""

from __future__ import annotations
from ralphman.testing import bootstrap  # noqa: F401

import os
import sys
import unittest
from pathlib import Path

import tempfile

from tools.feature_board.loop_registry_v2 import TOOLS as V2_TOOLS
from tools.feature_board.loop_registry_v2 import execute_tool as v2_execute_tool
from tools.feature_board.loop_registry_v2 import tool_metadata as v2_tool_metadata
from tools.feature_board.progress_update import TOOL_NAME, TOOL_SPEC, progress_update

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
        for _ in range(50):
            page = progress_update({"mode": "read", "offset": offset},
                                   record.read, record.write,
                                   max_read_size=1200)
            self.assertLessEqual(len(page), 1200)
            seen += page
            if "offset=" not in page:
                break
            nxt = int(page.split("offset=")[1].split(" ")[0])
            self.assertGreater(nxt, offset)
            offset = nxt
        # Paging covers the whole record: the last section is reachable
        # and the final page carries no continuation marker.
        self.assertIn("## Section 9", seen)
        self.assertNotIn("offset=", page)

class ReadModeTotalBudgetTests(unittest.TestCase):
    """The TOTAL rendered output (header + window + resume pointer) never
    exceeds ``max_read_size``, whichever position in the record the
    window starts at."""

    def _record(self, sections: int = 10, body: int = 480) -> Record:
        return Record("".join(
            "## Section %d\n\n%s\n" % (i, "y" * body) for i in range(sections)))

    def _page_offsets(self, record: Record, limit: int) -> list[int]:
        """Every offset a paged walk visits (the offsets the feed pins)."""
        offsets = [0]
        offset = 0
        for _ in range(200):
            page = progress_update({"mode": "read", "offset": offset},
                                   record.read, record.write,
                                   max_read_size=limit)
            self.assertLessEqual(len(page), limit,
                                 "page at offset %d exceeds the limit" % offset)
            if "offset=" not in page:
                break
            nxt = int(page.split("offset=")[1].split(" ")[0])
            self.assertGreater(nxt, offset)
            offset = nxt
            offsets.append(offset)
        return offsets

    def test_total_output_within_limit_across_sizes_and_positions(self):
        for limit in (200, 1000, 1200, 1201, 8000, 102400):
            record = self._record()
            total = len(record.read())
            for offset in self._page_offsets(record, limit):
                self.assertLess(offset, total)
                out = progress_update({"mode": "read", "offset": offset},
                                      record.read, record.write,
                                      max_read_size=limit)
                self.assertLessEqual(
                    len(out), limit,
                    "offset %d of a %d-char record at limit %d" % (
                        offset, total, limit))

    def test_record_smaller_than_limit_returns_whole_record(self):
        record = Record("x" * 100)
        out = progress_update({"mode": "read"}, record.read, record.write,
                              max_read_size=1000)
        self.assertIn("x" * 100, out)
        self.assertNotIn("omitted", out)
        self.assertLessEqual(len(out), 1000)

    def test_offset_near_end_stays_within_limit(self):
        record = self._record()
        total = len(record.read())
        for limit in (200, 1000, 8000):
            for offset in range(total - 50, total):
                out = progress_update({"mode": "read", "offset": offset},
                                      record.read, record.write,
                                      max_read_size=limit)
                self.assertLessEqual(len(out), limit)

    def test_tiny_limit_renders_pointer_only_and_paging_terminates(self):
        # A record far larger than any pointer-only limit: the output
        # is the bare resume pointer (no header, no record text) and
        # paging still advances and terminates within the limit.
        record = self._record()
        out = progress_update({"mode": "read"}, record.read, record.write,
                              max_read_size=60)
        self.assertLessEqual(len(out), 60)
        self.assertNotIn("progress record:", out)
        # Paging under a pointer-only limit still advances and ends.
        offsets = [0]
        offset = 0
        for _ in range(10):
            page = progress_update({"mode": "read", "offset": offset},
                                   record.read, record.write,
                                   max_read_size=60)
            self.assertLessEqual(len(page), 60)
            if "offset=" not in page:
                break
            nxt = int(page.split("offset=")[1].split(" ")[0])
            self.assertGreater(nxt, offset)
            offset = nxt
            offsets.append(offset)
        self.assertGreater(len(offsets), 1)

    def test_limit_smaller_than_the_pointer_template_hard_cuts(self):
        # The absolute floor: even the shortest pointer template does
        # not fit — the tool's own text is hard-cut to the limit (the
        # one sanctioned cut of the tool's inserted text).
        record = Record("abc\n")
        out = progress_update({"mode": "read"}, record.read, record.write,
                              max_read_size=10)
        self.assertLessEqual(len(out), 10)

    def test_none_limit_disables_the_cap(self):
        record = self._record()
        total = len(record.read())
        out = progress_update({"mode": "read"}, record.read, record.write,
                              max_read_size=None)
        self.assertIn(record.read(), out)
        self.assertIn("%d characters total" % total, out)
        self.assertNotIn("omitted", out)

    def test_default_offset_zero_omitted_pointer_names_real_offset(self):
        # A mid-section window at offset 0: the resume pointer's offset
        # must be the snapped end (re-reading from it must not replay).
        record = Record("\n\n".join("line %d" % i for i in range(50)))
        out = progress_update({"mode": "read"}, record.read, record.write,
                              max_read_size=200)
        nxt = int(out.split("offset=")[1].split(" ")[0])
        self.assertIn("omitted", out)
        self.assertLess(nxt, len(record.read()))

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
    def test_v2_registry_offers_progress_update(self):
        names = {spec["function"]["name"] for spec in V2_TOOLS}
        self.assertIn(TOOL_NAME, names)
        for core in ("run_command", "read_file", "write_file", "edit_file"):
            self.assertIn(core, names)

    def test_v2_dispatch_without_store_reports_error(self):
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

    def test_v2_dispatch_feed_reaches_the_tool_and_chain_passes_it_through(
            self):
        # Feed side: the resolved budget (``max_read_size``) reaches the
        # tool through dispatch. Chain side: the chain built from the
        # same settings carries the SAME number as the tool's ceiling,
        # so a within-budget read passes through with no marker.
        import tempfile
        from tools.core import build_default_chain
        sections = ["## Section %d\n\n%s\n" % (i, "y" * 480)
                    for i in range(10)]
        record = Record("".join(sections))
        settings = {"toolPolicy": {"progressRead": {"chars": 2000}}}
        chain = build_default_chain("loop", settings)
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v2_execute_tool(
                TOOL_NAME, {"mode": "read"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
                progress_read=record.read, progress_write=record.write,
                max_read_size=2000, policy_chain=chain,
            )
        self.assertLessEqual(len(outcome.result), 2000)
        self.assertIn("offset=", outcome.result)
        self.assertNotIn("truncated", outcome.result)

    def test_v2_dispatch_without_max_read_size_keeps_the_module_default(
            self):
        # A dispatch that feeds no budget (standalone callers): the
        # module default caps the read, and the chain-less default
        # never bites.
        sections = ["## Section %d\n\n%s\n" % (i, "y" * 480)
                    for i in range(20)]
        record = Record("".join(sections))
        from tools.feature_board.progress_update import DEFAULT_MAX_READ_SIZE
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v2_execute_tool(
                TOOL_NAME, {"mode": "read"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
                progress_read=record.read, progress_write=record.write,
                policy_chain=None,
            )
        self.assertLessEqual(len(outcome.result), DEFAULT_MAX_READ_SIZE)

    def test_v2_metadata_labels_progress_update(self):
        metadata = v2_tool_metadata(TOOL_NAME, {"mode": "replace"})
        self.assertEqual(metadata["label"], "progress_update (mode=replace)")
        self.assertEqual(metadata["mode"], "replace")

    def test_tool_spec_shape(self):
        self.assertEqual(TOOL_SPEC["function"]["name"], TOOL_NAME)
        properties = TOOL_SPEC["function"]["parameters"]["properties"]
        self.assertEqual(set(properties),
                         {"mode", "content", "edits", "offset"})

if __name__ == "__main__":
    unittest.main()
