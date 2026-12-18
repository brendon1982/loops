"""System-prompt builder tests: the ``## Project guidance`` section.

Run with:  python -m unittest ralphman.loop.tests.test_context -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared.prompts import DEFAULT_PROMPT, WORKTREE_CLAUSE  # noqa: E402
from ralphman.loop.context import build_system_prompt  # noqa: E402

GOAL = "Goal: do the thing."


class GuidanceSectionTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-context-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def build(self, **overrides):
        kwargs = dict(
            workspace=self.workspace,
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=GOAL,
            shell_label="test-shell",
            instructions="BASE INSTRUCTIONS MARKER",
        )
        kwargs.update(overrides)
        return build_system_prompt(**kwargs)

    def test_guidance_section_present_when_file_exists(self):
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT", encoding="utf-8")
        prompt = self.build(
            prompt_files=["AGENTS.md"],
            project_guidance_hint="FOLLOW THE CONVENTIONS.")
        self.assertIn("## Project guidance", prompt)
        self.assertIn("FOLLOW THE CONVENTIONS.", prompt)
        self.assertIn("### AGENTS.md", prompt)
        self.assertIn("GUIDANCE SENTINEL TEXT", prompt)

    def test_guidance_section_absent_when_prompt_files_empty(self):
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT", encoding="utf-8")
        prompt = self.build(prompt_files=[])
        self.assertNotIn("## Project guidance", prompt)
        self.assertNotIn("GUIDANCE SENTINEL TEXT", prompt)

    def test_guidance_section_absent_when_no_file_exists(self):
        prompt = self.build(prompt_files=["MISSING.md"])
        self.assertNotIn("## Project guidance", prompt)

    def test_guidance_section_omitted_hint_when_blank(self):
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT", encoding="utf-8")
        prompt = self.build(prompt_files=["AGENTS.md"],
                            project_guidance_hint="   ")
        self.assertIn("## Project guidance", prompt)
        self.assertNotIn("FOLLOW THE CONVENTIONS", prompt)

    def test_guidance_section_comes_after_base_before_run_context(self):
        (self.workspace / "AGENTS.md").write_text(
            "GUIDANCE SENTINEL TEXT", encoding="utf-8")
        prompt = self.build(prompt_files=["AGENTS.md"])
        base_at = prompt.index("BASE INSTRUCTIONS MARKER")
        guidance_at = prompt.index("## Project guidance")
        run_context_at = prompt.index("# Run context")
        self.assertLess(base_at, guidance_at)
        self.assertLess(guidance_at, run_context_at)

    def test_prompt_file_limit_truncates_content(self):
        (self.workspace / "AGENTS.md").write_text(
            "y" * 500, encoding="utf-8")
        prompt = self.build(prompt_files=["AGENTS.md"],
                            prompt_file_limit=100)
        self.assertIn("... [truncated]", prompt)
        self.assertNotIn("y" * 500, prompt)

    def test_no_guidance_section_by_default(self):
        # Without ``prompt_files`` the builder keeps the old shape:
        # base instructions straight into ``# Run context``.
        prompt = self.build()
        self.assertNotIn("## Project guidance", prompt)
        self.assertIn("# Run context", prompt)


class RunContextTimestampTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-context-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def build(self, **overrides):
        kwargs = dict(
            workspace=self.workspace,
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=GOAL,
            shell_label="test-shell",
            instructions="BASE INSTRUCTIONS MARKER",
        )
        kwargs.update(overrides)
        return build_system_prompt(**kwargs)

    def test_timestamp_lines_absent_by_default(self):
        prompt = self.build()
        self.assertNotIn("Iteration:", prompt)
        self.assertNotIn("Started:", prompt)
        self.assertNotIn("Now:", prompt)

    def test_timestamp_lines_present_when_provided(self):
        prompt = self.build(iteration=3, started=1000000.0, now=2000000.0)
        self.assertIn("Iteration: 3", prompt)
        self.assertIn("Started: ", prompt)
        self.assertIn("Now: ", prompt)

    def test_timestamp_lines_inside_run_context_before_goal(self):
        prompt = self.build(iteration=1, started=1000000.0, now=2000000.0)
        run_context_at = prompt.index("# Run context")
        iteration_at = prompt.index("Iteration: 1")
        goal_at = prompt.index("## Goal")
        self.assertLess(run_context_at, iteration_at)
        self.assertLess(iteration_at, goal_at)

    def test_timestamp_format_has_no_timezone(self):
        import time
        ts = time.mktime(time.strptime("2026-01-02 03:04:05",
                                       "%Y-%m-%d %H:%M:%S"))
        prompt = self.build(started=ts)
        self.assertIn("Started: 2026-01-02 03:04:05", prompt)


class UserCommentsSectionTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-context-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def build(self, **overrides):
        kwargs = dict(
            workspace=self.workspace,
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=GOAL,
            shell_label="test-shell",
            instructions="BASE INSTRUCTIONS MARKER",
        )
        kwargs.update(overrides)
        return build_system_prompt(**kwargs)

    def test_comments_section_absent_when_no_comments(self):
        prompt = self.build()
        self.assertNotIn("## User comments", prompt)

    def test_comments_section_absent_when_empty_list(self):
        prompt = self.build(comments=[])
        self.assertNotIn("## User comments", prompt)

    def test_comments_section_present_with_rows(self):
        import time
        ts = time.mktime(time.strptime("2026-01-02 03:04:05",
                                       "%Y-%m-%d %H:%M:%S"))
        prompt = self.build(comments=[{"created": ts, "text": "steer left"}])
        self.assertIn("## User comments", prompt)
        self.assertIn("- 2026-01-02 03:04:05 steer left", prompt)

    def test_comments_rows_oldest_first(self):
        prompt = self.build(comments=[
            {"created": 1000000.0, "text": "FIRST ROW"},
            {"created": 2000000.0, "text": "SECOND ROW"},
        ])
        first_at = prompt.index("FIRST ROW")
        second_at = prompt.index("SECOND ROW")
        self.assertLess(first_at, second_at)

    def test_comments_rows_carry_no_author(self):
        prompt = self.build(comments=[
            {"created": 1000000.0, "text": "row text",
             "author": "AUTHOR-SENTINEL-NAME"},
        ])
        self.assertNotIn("AUTHOR-SENTINEL-NAME", prompt)

    def test_comments_not_truncated(self):
        long_text = "z" * 5000
        prompt = self.build(comments=[{"created": 1000000.0,
                                       "text": long_text}])
        self.assertIn(long_text, prompt)
        self.assertNotIn("[truncated", prompt)

    def test_comments_section_after_progress_record(self):
        prompt = self.build(
            progress_text="PROGRESS SENTINEL",
            comments=[{"created": 1000000.0, "text": "row"}])
        progress_at = prompt.index("## Progress record")
        comments_at = prompt.index("## User comments")
        self.assertLess(progress_at, comments_at)

    def test_comment_without_timestamp_renders_text_only(self):
        prompt = self.build(comments=[{"created": None, "text": "no ts"}])
        self.assertIn("- no ts", prompt)


class WorkspaceNoteTest(unittest.TestCase):
    """The system prompt states the absolute workspace directory."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-context-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def build(self, **overrides):
        kwargs = dict(
            workspace=self.workspace,
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=GOAL,
            shell_label="test-shell",
            instructions="BASE INSTRUCTIONS MARKER",
        )
        kwargs.update(overrides)
        return build_system_prompt(**kwargs)

    def test_note_states_the_absolute_workspace_directory(self):
        prompt = self.build()
        self.assertIn("workspace directory", prompt)
        self.assertIn(os.path.abspath(self.tmpdir), prompt)

    def test_note_follows_the_base_prompt(self):
        # The note rides on every system prompt (append pattern), so
        # stale stored instruction text cannot hide it.
        prompt = self.build()
        self.assertLess(prompt.index("BASE INSTRUCTIONS MARKER"),
                        prompt.index("workspace directory"))

    def test_note_uses_the_workspace_argument_not_cwd(self):
        other = Path(tempfile.mkdtemp(prefix="ralphman-loop-context-other-"))
        try:
            prompt = self.build(workspace=other)
            self.assertIn(os.path.abspath(other), prompt)
        finally:
            shutil.rmtree(other, ignore_errors=True)


class WorktreeClauseTest(unittest.TestCase):
    """The worktree clause rides on top of the base instruction text.

    The clause is appended by the builder when the loop runs in a
    feature worktree — never folded into ``DEFAULT_PROMPT`` — so a
    stale or customised base prompt still carries the rule and no
    stale-refresh registration of an old default is needed (the base
    text does not change).
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-context-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def build(self, **overrides):
        kwargs = dict(
            workspace=self.workspace,
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=GOAL,
            shell_label="test-shell",
            instructions="BASE INSTRUCTIONS MARKER",
        )
        kwargs.update(overrides)
        return build_system_prompt(**kwargs)

    def test_clause_absent_by_default(self):
        prompt = self.build()
        self.assertNotIn(WORKTREE_CLAUSE, prompt)

    def test_clause_absent_when_worktree_false(self):
        prompt = self.build(worktree=False)
        self.assertNotIn(WORKTREE_CLAUSE, prompt)

    def test_clause_present_when_worktree_true(self):
        prompt = self.build(worktree=True)
        self.assertIn(WORKTREE_CLAUSE, prompt)
        self.assertIn("feature branch in a worktree", prompt)
        self.assertIn("never merge or push", prompt)

    def test_clause_follows_the_base_prompt_and_workspace_note(self):
        # Append pattern: the clause must ride AFTER the base text and
        # the workspace note, so neither can hide it.
        prompt = self.build(worktree=True)
        self.assertLess(prompt.index("BASE INSTRUCTIONS MARKER"),
                        prompt.index(WORKTREE_CLAUSE))
        self.assertLess(prompt.index("workspace directory"),
                        prompt.index(WORKTREE_CLAUSE))

    def test_clause_not_part_of_the_default_base_prompt(self):
        # The base must not claim worktree mode for plain
        # single-workspace runs, and because the base text does not
        # change, no stale-refresh registration of the old default is
        # needed (see the stale_prompts mechanism: it replaces stored
        # rows whose text matches a registered stale default verbatim).
        self.assertNotIn(WORKTREE_CLAUSE, DEFAULT_PROMPT)
        self.assertNotIn("worktree", DEFAULT_PROMPT.lower())


if __name__ == "__main__":
    unittest.main()
