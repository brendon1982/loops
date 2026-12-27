"""Tests for the `code_search_node` tool (curated structural queries)."""

import unittest
from pathlib import Path

from tools.code_tools.code_search_node import (
    DEFAULT_MAX_RESULTS,
    DEFAULT_MIN_LINES,
    TOOL_NAME,
    TOOL_SPEC,
    code_search_node,
)

FIXTURE = "tests/fixtures/code_tools/queries_sample.py"  # repo-root relative


def _ws():
    return Path(__file__).resolve().parent.parent.parent


class SearchNodeTests(unittest.TestCase):

    def test_tool_spec_shape(self):
        assert TOOL_NAME == "code_search_node"
        fn = TOOL_SPEC["function"]
        assert fn["name"] == "code_search_node"
        params = fn["parameters"]["properties"]
        assert set(params) == {"kind", "path", "min_lines", "base"}
        assert fn["parameters"]["required"] == ["kind"]
        assert params["kind"]["enum"] == [
            "long_function",
            "bare_except",
            "class_inheriting",
            "todo_comment",
        ]


    def test_long_function_finds_only_the_long_one(self):
        out = code_search_node("long_function", _ws(), path=FIXTURE)
        assert "long_function" in out
        assert "61 lines" in out
        # The 10-line decoy must not match at the default threshold.
        assert "short_function" not in out


    def test_long_function_min_lines_filter(self):
        out = code_search_node("long_function", _ws(), path=FIXTURE, min_lines=10)
        assert "long_function" in out
        assert "handler" in out  # 12-line body
        assert "short_function" not in out  # 8-line body
        assert "61 lines" in out
        assert "12 lines" in out


    def test_long_function_default_min_lines_is_50(self):
        assert DEFAULT_MIN_LINES == 50
        # A 12-line function must not match at the default threshold.
        out = code_search_node("long_function", _ws(), path=FIXTURE)
        assert "handler" not in out


    def test_bare_except_finds_bare_and_pass_only(self):
        out = code_search_node("bare_except", _ws(), path=FIXTURE)
        # Two bare excepts, both with pass-only bodies.
        assert out.count("bare_except ") == 2
        assert "Child::method" in out
        assert "handler" in out
        assert "body is pass" in out
        # Typed excepts (ValueError, TypeError) must not match.
        assert "ValueError" not in out
        assert "TypeError" not in out


    def test_class_inheriting_finds_only_matching_base(self):
        out = code_search_node("class_inheriting", _ws(), path=FIXTURE, base="Base")
        assert "Child" in out
        assert "base: Base" in out
        # Decoys: Base itself and Other(ValueError).
        assert "Other" not in out
        assert "ValueError" not in out


    def test_class_inheriting_other_base(self):
        out = code_search_node("class_inheriting", _ws(), path=FIXTURE,
                             base="ValueError")
        assert "Other" in out
        assert "Child" not in out


    def test_todo_comment_finds_todo_and_fixme(self):
        out = code_search_node("todo_comment", _ws(), path=FIXTURE)
        assert "# TODO: fix this later" in out
        assert "# FIXME: this is broken" in out
        assert out.count("todo_comment ") == 2


    def test_unknown_kind_error_is_actionable(self):
        out = code_search_node("bogus_kind", _ws())
        assert out == (
            "Unknown kind 'bogus_kind'. Valid kinds: long_function, "
            "bare_except, class_inheriting, todo_comment."
        )


    def test_class_inheriting_without_base_error_is_actionable(self):
        out = code_search_node("class_inheriting", _ws(), path=FIXTURE)
        assert out == (
            "kind 'class_inheriting' requires the 'base' parameter "
            "(the class name to search for)."
        )


    def test_no_matches_message_is_actionable(self):
        out = code_search_node("long_function", _ws(), path=FIXTURE, min_lines=1000)
        assert out == (
            "No matches for kind 'long_function'. Try a different kind or "
            "widen the path."
        )


    def test_max_results_cap_reports_true_total(self):
        out = code_search_node("todo_comment", _ws(), path=FIXTURE, max_results=1)
        assert out.count("todo_comment ") == 1
        assert "1 more matches not shown" in out
        assert "cap: 1 results" in out


    def test_default_max_results_is_20(self):
        assert DEFAULT_MAX_RESULTS == 20


    def test_path_escapes_workspace(self):
        out = code_search_node("todo_comment", _ws(), path="../outside")
        assert out.startswith("error: path escapes the workspace")


    def test_missing_path(self):
        out = code_search_node("todo_comment", _ws(), path="no/such/file.py")
        assert out == "error: no such file or directory: no/such/file.py"


    def test_directory_search_finds_fixture_among_others(self):
        out = code_search_node(
            "class_inheriting", _ws(),
            path="tests/fixtures/code_tools", base="Base",
        )
        assert "Child" in out
        assert "queries_sample.py" in out


if __name__ == "__main__":
    unittest.main()
