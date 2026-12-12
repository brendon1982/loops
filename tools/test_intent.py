"""Unit tests for intent signatures (semantic duplicate detection)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.duplicates import (
    ACTION_BLOCK,
    ACTION_RUN,
    ACTION_WARN,
    DuplicateState,
    evaluate_call,
)
from tools.intent import (  # noqa: E402
    board_intent,
    canonical_json,
    feature_intent,
    intent_signature,
    operation_key,
    shell_intent,
)


class StructuredToolIntentTests(unittest.TestCase):
    def test_read_file(self):
        self.assertEqual(
            intent_signature("read_file", {"path": "src/app.py"}),
            "read:src/app.py",
        )

    def test_write_file_ignores_mode(self):
        self.assertEqual(
            intent_signature("write_file", {"path": "a.css", "mode": "append"}),
            intent_signature("write_file", {"path": "a.css", "mode": "create"}),
        )
        self.assertEqual(
            intent_signature("write_file", {"path": "a.css"}), "write:a.css"
        )

    def test_edit_file(self):
        self.assertEqual(
            intent_signature(
                "edit_file",
                {"path": "a.css", "edits": [{"find": "x", "replace": "y"}]},
            ),
            "edit:a.css",
        )

    def test_unknown_tool_falls_back(self):
        self.assertEqual(intent_signature("nope", {}), "other:nope")

    def test_search_file_signature(self):
        self.assertEqual(
            intent_signature("search_file",
                             {"pattern": "wireStream", "path": "board.js"}),
            "search:board.js:wireStream",
        )

    def test_search_file_same_pattern_same_path_collapses(self):
        first = intent_signature("search_file",
                                 {"pattern": "wireStream",
                                  "path": "board.js"})
        second = intent_signature("search_file",
                                  {"pattern": "wireStream",
                                   "path": "board.js",
                                   "regex": True})
        self.assertEqual(first, second)

    def test_search_file_different_pattern_is_distinct(self):
        first = intent_signature("search_file",
                                 {"pattern": "wireStream",
                                  "path": "board.js"})
        second = intent_signature("search_file",
                                  {"pattern": "wireStreamX",
                                   "path": "board.js"})
        self.assertNotEqual(first, second)

    def test_search_file_different_path_is_distinct(self):
        first = intent_signature("search_file",
                                 {"pattern": "wireStream",
                                  "path": "board.js"})
        second = intent_signature("search_file",
                                  {"pattern": "wireStream",
                                   "path": "core.js"})
        self.assertNotEqual(first, second)

    def test_search_file_without_path_is_workspace_wide(self):
        self.assertEqual(
            intent_signature("search_file", {"pattern": "wireStream"}),
            "search:*:wireStream",
        )


class OperationKeyTests(unittest.TestCase):
    """`operation_key` is the duplicate-detection key used by ralph.py."""

    def test_run_command_uses_intent_signature(self):
        args = {"command": "cat >> style.css <<'EOF'\n.a { color: red; }\nEOF"}
        self.assertEqual(
            operation_key("run_command", args),
            intent_signature("run_command", args),
        )

    def test_canonical_argument_order(self):
        """Key order in the argument dict must not change the key."""
        first = operation_key(
            "read_file", {"path": "a.txt", "start_line": 1, "end_line": 5}
        )
        second = operation_key(
            "read_file", {"end_line": 5, "start_line": 1, "path": "a.txt"}
        )
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("read_file:"))
        self.assertNotEqual(first, "read_file")

    def test_canonical_json_format(self):
        text = canonical_json({"b": 1, "a": "\u00e9"})
        self.assertEqual(text, '{"a":"\u00e9","b":1}')

    def test_nested_edit_hunks(self):
        """Different hunks on the same path get different keys."""
        base = {"path": "app.py", "edits": [{"find": "x", "replace": "y"}]}
        other = {"path": "app.py", "edits": [{"find": "x", "replace": "z"}]}
        reordered = {
            "path": "app.py",
            "edits": [{"replace": "y", "find": "x"}],
        }
        self.assertNotEqual(operation_key("edit_file", base),
                            operation_key("edit_file", other))
        self.assertEqual(operation_key("edit_file", base),
                         operation_key("edit_file", reordered))

    def test_content_changes(self):
        first = operation_key(
            "write_file", {"path": "a.txt", "content": "hello", "mode": "create"}
        )
        second = operation_key(
            "write_file", {"path": "a.txt", "content": "world", "mode": "create"}
        )
        self.assertNotEqual(first, second)

    def test_equal_length_content_changes(self):
        """Same byte length, different content: still distinct keys."""
        first = operation_key(
            "write_file", {"path": "a.txt", "content": "AAAA", "mode": "create"}
        )
        second = operation_key(
            "write_file", {"path": "a.txt", "content": "BBBB", "mode": "create"}
        )
        self.assertEqual(len("AAAA"), len("BBBB"))
        self.assertNotEqual(first, second)

    def test_read_ranges_distinct(self):
        first = operation_key(
            "read_file", {"path": "a.txt", "start_line": 1, "end_line": 5}
        )
        second = operation_key(
            "read_file", {"path": "a.txt", "start_line": 6, "end_line": 10}
        )
        self.assertNotEqual(first, second)

    def test_css_appends_collapse_to_one_intent(self):
        """run_command keeps collapsing same-target appends to one key."""
        keys = {
            operation_key(
                "run_command",
                {
                    "command": (
                        "cat >> ralphman/static/css/components.css <<'EOF'\n"
                        f".rule{i} {{ color: red; }}\nEOF"
                    )
                },
            )
            for i in range(5)
        }
        self.assertEqual(len(keys), 1)
        self.assertIn("ralphman/static/css/components.css", keys.pop())


class ShellIntentTests(unittest.TestCase):
    def test_read_commands(self):
        self.assertEqual(shell_intent("cat src/app.py"), "read:src/app.py")
        self.assertEqual(shell_intent("head -50 notes.md"), "read:notes.md")
        self.assertEqual(shell_intent("ls tests/"), "read:tests/")

    def test_write_commands(self):
        self.assertEqual(shell_intent("mkdir -p src/tools"), "write:src/tools")
        self.assertEqual(shell_intent("rm old.txt"), "write:old.txt")

    def test_append_commands(self):
        self.assertEqual(
            shell_intent("echo rule >> style.css"), "append:style.css"
        )
        self.assertEqual(shell_intent("tee -a log.txt"), "append:log.txt")

    def test_test_commands(self):
        self.assertEqual(shell_intent("python -m unittest test_ralph"), "test:test_ralph")
        self.assertEqual(shell_intent("pytest tools/test_tools.py"), "test:tools/test_tools.py")
        self.assertEqual(shell_intent("node ralphman/tests/run-all.js"), "test:ralphman/tests/run-all.js")

    def test_git_commands(self):
        self.assertEqual(shell_intent("git commit -m 'msg'"), "commit:repo")
        self.assertEqual(shell_intent("git status"), "read:repo")
        self.assertEqual(shell_intent("git log --oneline -5"), "read:repo")
        self.assertEqual(shell_intent("git push"), "other:repo")

    def test_env_prefix_stripped(self):
        self.assertEqual(shell_intent("FOO=1 cat a.txt"), "read:a.txt")

    def test_unparseable_falls_back_to_prefix(self):
        sig = shell_intent("some-weird-tool --flag value")
        self.assertTrue(sig.startswith("other:"))

    def test_chain_splits_into_composite_key(self):
        "`&&`-packed commands classify every segment, not just the head."""
        self.assertEqual(
            shell_intent("cat GOAL.md && ls tests"),
            "read:GOAL.md+read:tests",
        )
        self.assertEqual(
            shell_intent("pytest tests && git status"),
            "read:repo+test:pytest",
        )

    def test_chain_order_does_not_matter(self):
        """Composite keys are sorted, so chain order is irrelevant."""
        self.assertEqual(
            shell_intent("ls tests && cat GOAL.md"),
            shell_intent("cat GOAL.md && ls tests"),
        )
        self.assertEqual(
            shell_intent("git status && pytest tests"),
            shell_intent("pytest tests && git status"),
        )

    def test_semicolon_chain_splits(self):
        self.assertEqual(
            shell_intent("cat GOAL.md; ls"),
            "read:GOAL.md+read:ls",
        )
        self.assertEqual(
            shell_intent("cat GOAL.md ; ls"),
            "read:GOAL.md+read:ls",
        )

    def test_ls_without_args_keys_on_program(self):
        # ``ls`` with no arguments keys on the program name.
        self.assertEqual(shell_intent("ls"), "read:ls")

    def test_ls_with_dir_arg_keys_on_dir(self):
        # ``ls tests`` keys on the directory argument (the text parser
        # and the Tree-sitter parser agree on this).
        self.assertEqual(shell_intent("ls tests"), "read:tests")

    def test_separator_inside_quotes_does_not_split(self):
        self.assertEqual(shell_intent("echo \"a && b\" > f.txt"), "append:f.txt")

    def test_leading_cd_segment_stripped(self):
        "`cd <path> && ...` keys on the real command, not on `cd`."""
        self.assertEqual(
            shell_intent("cd C:/systems/loops && cat GOAL.md"),
            "read:GOAL.md",
        )
        self.assertEqual(
            shell_intent("cd C:/systems/loops && pytest tests && git status"),
            "read:repo+test:pytest",
        )
        self.assertEqual(shell_intent("cd .. && ls"), "read:ls")

    def test_bare_cd_alone_is_not_stripped(self):
        """A lone `cd` has no remainder; it keeps its own key."""
        self.assertEqual(shell_intent("cd"), "other:cd")
        self.assertEqual(shell_intent("cd C:/x"), "other:cd")

    def test_pipe_is_not_split(self):
        """A pipeline stays one logical operation keyed on its head."""
        self.assertEqual(
            shell_intent("cat GOAL.md | grep Ralph"),
            "read:GOAL.md",
        )

    def test_css_append_runaway_collapses(self):
        """Run 204303: 178 'append one CSS rule' calls share one intent."""
        sigs = {
            shell_intent(f"cat >> ralphman/static/css/components.css <<'EOF'\n.rule{i} {{ color: red; }}\nEOF")
            for i in range(5)
        }
        # Heredoc bodies differ but the primary target is the same file.
        self.assertEqual(len(sigs), 1)
        self.assertIn("ralphman/static/css/components.css", sigs.pop())

    def test_slice_rereads_collapses(self):
        """Run 212117: re-reading slices of the same file share one intent."""
        sigs = {
            shell_intent(f"python -c \"print(open('data.jsonl').readlines()[{i}:{i+1}])\"")
            for i in range(5)
        }
        self.assertEqual(len(sigs), 1)


class BoardIntentTests(unittest.TestCase):
    """Board tool signatures: per-goal and listing operations."""

    def test_per_goal_tools_collapse_to_goal_id(self):
        for name in ("goal_read", "goal_update", "goal_delete",
                     "goal_move", "board_history", "goal_tag",
                     "goal_link", "goal_comment", "goal_watch"):
            with self.subTest(tool=name):
                self.assertEqual(
                    intent_signature(name, {"goal_id": "abc123"}),
                    "goal:abc123",
                )

    def test_per_goal_tools_ignore_other_arguments(self):
        first = intent_signature("goal_update",
                                 {"goal_id": "abc", "title": "x"})
        second = intent_signature("goal_update",
                                  {"goal_id": "abc", "column": "done"})
        self.assertEqual(first, second)
        self.assertEqual(first, "goal:abc")

    def test_per_goal_missing_goal_id(self):
        self.assertEqual(intent_signature("goal_read", {}),
                         "goal:unknown")

    def test_listing_tools_use_column(self):
        self.assertEqual(
            intent_signature("goal_list", {"column": "wip"}),
            "board:list:wip",
        )

    def test_listing_filter_precedence(self):
        self.assertEqual(
            board_intent("board_search", {"search": "crash", "column": "todo"}),
            "board:list:crash",
        )
        self.assertEqual(
            board_intent("board_query", {"query": "SELECT 1"}),
            "board:list:SELECT 1",
        )
        self.assertEqual(
            board_intent("board_search", {"tag": "urgent"}),
            "board:list:urgent",
        )

    def test_listing_without_filter_is_all(self):
        self.assertEqual(intent_signature("goal_list", {}),
                         "board:list:all")
        self.assertEqual(intent_signature("board_stats", {}),
                         "board:list:all")
        self.assertEqual(intent_signature("goal_events", {}),
                         "board:list:all")

    def test_goal_create_is_listing(self):
        """goal_create has no goal_id yet: it is a listing-style intent."""
        self.assertEqual(intent_signature("goal_create",
                                          {"column": "todo"}),
                         "board:list:todo")

    def test_operation_key_uses_board_signature(self):
        args = {"goal_id": "abc123", "title": "x"}
        self.assertEqual(operation_key("goal_update", args),
                         "goal:abc123")
        other = {"goal_id": "abc123", "column": "done"}
        self.assertEqual(operation_key("goal_update", args),
                         operation_key("goal_update", other))

    def test_operation_key_listing_collapses(self):
        first = operation_key("goal_list", {"column": "wip"})
        second = operation_key("goal_list", {"column": "wip", "limit": 5})
        self.assertEqual(first, second)
        self.assertEqual(first, "board:list:wip")

    def test_non_board_unknown_tool_still_falls_back(self):
        self.assertEqual(intent_signature("nope", {}), "other:nope")

    def test_operation_key_search_file_uses_intent_signature(self):
        args = {"pattern": "wireStream", "path": "board.js"}
        self.assertEqual(operation_key("search_file", args),
                         "search:board.js:wireStream")
        self.assertEqual(operation_key("search_file", args),
                         intent_signature("search_file", args))


class SearchFileLadderTests(unittest.TestCase):
    """A repeated identical search_file call trips the duplicate ladder."""

    def _simulate(self, name, arguments, result, calls):
        """Run the ladder for `calls` identical calls; return decisions.

        Mirrors the loop's bookkeeping: the key comes from
        ``operation_key``, and ``same_count`` is incremented after each
        executed (non-blocked) call whose result matches the last one.
        """
        key = operation_key(name, arguments)
        self.assertIsNotNone(key)
        state = None
        decisions = []
        for _ in range(calls):
            decision = evaluate_call(state)
            decisions.append(decision)
            if decision.action in (ACTION_RUN, ACTION_WARN):
                if state is not None and state.last_result == result:
                    state.same_count += 1
                else:
                    state = DuplicateState(last_result=result)
        return decisions

    def test_identical_search_warns_then_blocks(self):
        args = {"pattern": "wireStream", "path": "board.js"}
        decisions = self._simulate("search_file", args, "3 matches", 3)
        self.assertEqual(decisions[0].action, ACTION_RUN)
        self.assertEqual(decisions[1].action, ACTION_WARN)
        self.assertEqual(decisions[2].action, ACTION_BLOCK)

    def test_different_pattern_does_not_trip_ladder(self):
        # Two genuinely different searches never share a key, so each
        # call is a fresh first sighting: always run.
        seen = set()
        for pattern in ("alpha", "beta", "gamma"):
            key = operation_key("search_file",
                                {"pattern": pattern, "path": "board.js"})
            self.assertNotIn(key, seen)
            seen.add(key)
            decision = evaluate_call(None)
            self.assertEqual(decision.action, ACTION_RUN)


class FeatureIntentTests(unittest.TestCase):
    """Feature tool signatures: per-feature and listing operations."""

    def test_per_feature_tools_collapse_to_feature_id(self):
        for name in ("feature_read", "feature_update", "feature_delete",
                     "feature_pipeline"):
            with self.subTest(tool=name):
                self.assertEqual(
                    intent_signature(name, {"feature_id": "feat1"}),
                    "feature:feat1",
                )

    def test_per_feature_tools_ignore_other_arguments(self):
        first = intent_signature("feature_pipeline",
                                 {"feature_id": "feat1", "runs_limit": 5})
        second = intent_signature("feature_pipeline",
                                  {"feature_id": "feat1"})
        self.assertEqual(first, second)
        self.assertEqual(first, "feature:feat1")

    def test_per_feature_missing_feature_id(self):
        self.assertEqual(intent_signature("feature_read", {}),
                         "feature:unknown")

    def test_listing_tools_use_status_or_title(self):
        self.assertEqual(
            feature_intent("feature_list", {"status": "running"}),
            "feature:list:running",
        )
        self.assertEqual(
            feature_intent("feature_create", {"title": "Alpha"}),
            "feature:list:Alpha",
        )

    def test_listing_without_filter_is_all(self):
        self.assertEqual(intent_signature("feature_list", {}),
                         "feature:list:all")
        self.assertEqual(intent_signature("feature_create", {}),
                         "feature:list:all")

    def test_operation_key_uses_feature_signature(self):
        args = {"feature_id": "feat1", "runs_limit": 5}
        self.assertEqual(operation_key("feature_pipeline", args),
                         "feature:feat1")
        other = {"feature_id": "feat1"}
        self.assertEqual(operation_key("feature_pipeline", args),
                         operation_key("feature_pipeline", other))

    def test_pipeline_events_scopes_to_run_and_step(self):
        # pipeline_events carries run_id/step_id, not feature_id: the
        # transcript of one step is one intent regardless of paging.
        first = intent_signature("pipeline_events",
                                 {"run_id": 1, "step_id": 2})
        second = intent_signature("pipeline_events",
                                  {"run_id": 1, "step_id": 2, "after": 5})
        self.assertEqual(first, second)
        self.assertEqual(first, "pipeline_events:1:2")


if __name__ == "__main__":
    unittest.main()
