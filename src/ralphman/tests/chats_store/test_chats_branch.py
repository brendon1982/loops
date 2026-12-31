#!/usr/bin/env python3
"""Branch-operation tests for the chat storage abstraction.

Covers the ``BranchOperations`` mixin: verbatim-seq prefix copy with
continued inserts, run-scoped/queued/side-table exclusion, the
compaction id-coverage rule, catalogue row policy (title prefix,
classified, scoped_root, position), and every cut-validity rejection
rule (dangling parkable at cut, straddling tool-call group). Store
construction goes through the shared template harness
(``db_template.py``); no test touches the real ``ralphman/data/``.

Run with:  python -m unittest ralphman.tests.chats_store.test_chats_branch -v
"""

import sys
import unittest

sys.path.insert(0, sys.path[0])
# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from chats_helpers import (  # noqa: E402
    ChatNotFoundError,
    ChatTemplateMixin,
    chat_db_path,
    inspect_connect,
)
# Import through the SAME bare ``chats`` package the store was built
# from (``chats_helpers`` above): ``ralphman.chats.branch`` and
# ``chats.branch`` are two distinct module objects with distinct class
# objects, and ``assertRaises`` compares by identity — catching the
# wrong twin would let the raise propagate instead of passing.
from chats.branch import BranchCutInvalidError, BranchOperations  # noqa: E402


def _tool_calls(*names_ids):
    """Build the ``tool_calls`` argument for an assistant message.

    The engine's normalized shape (``shared.normalization``):
    ``{"id": ..., "type": "function", "function": {"name", ...}}``
    with the call id at the TOP level of each entry — the shape
    ``chat_engine.park`` and the batch executor read. ``add_message``
    JSON-encodes the list itself, so the argument is the list of
    dicts, never pre-serialized text.
    """
    return [
        {"id": call_id, "type": "function",
         "function": {"name": name, "arguments": "{}"}}
        for name, call_id in names_ids
    ]


class BranchPrefixCopyTests(ChatTemplateMixin, unittest.TestCase):
    """The prefix copy: verbatim seqs, exclusions, continued inserts."""

    def setUp(self):
        super().setUp()
        self.source = self.store.create_chat("Source")["id"]
        self.store.add_message(self.source, "user", "hello")          # 1
        self.store.add_message(self.source, "assistant", "hi there")  # 2

    def _branch(self, at_seq):
        return self.store.branch_chat(self.source, at_seq)

    def test_verbatim_seq_copy_and_continued_inserts(self):
        branch = self._branch(1)
        copied = self.store.list_messages(branch["id"])
        self.assertEqual([m["seq"] for m in copied], [1])
        self.assertEqual([m["content"] for m in copied], ["hello"])
        # Inserting after the branch continues from MAX(seq), not from 1.
        appended = self.store.add_message(branch["id"], "user", "new turn")
        self.assertEqual(appended["seq"], 2)
        # The source is untouched by the branch's own inserts.
        self.assertEqual(len(self.store.list_messages(self.source)), 2)

    def test_cut_includes_the_cut_message(self):
        branch = self._branch(2)
        copied = self.store.list_messages(branch["id"])
        self.assertEqual([m["seq"] for m in copied], [1, 2])
        self.assertEqual([m["content"] for m in copied], ["hello", "hi there"])

    def test_content_and_columns_copied_verbatim(self):
        self.store.add_message(self.source, "user", "with attachment",
                               attachments=[{"name": "a.png",
                                             "mime": "image/png",
                                             "data": "AA=="}])
        self.store.add_message(self.source, "assistant", "ack",
                               usage={"prompt_tokens": 10,
                                      "completion_tokens": 2})
        branch = self._branch(4)
        copied = self.store.list_messages(branch["id"])
        self.assertEqual(copied[2]["attachments"],
                         [{"name": "a.png", "mime": "image/png",
                           "data": "AA=="}])
        self.assertEqual(copied[3]["usage"],
                         {"prompt_tokens": 10, "completion_tokens": 2})

    def test_run_scoped_rows_never_copied(self):
        run = self.store.create_subagent_run(self.source, "brief")
        self.store.append_subagent_message(run["id"], "user", "run msg")
        branch = self._branch(2)
        # The branch owns no subagent runs at all (catalogue rows are
        # not copied), so its transcript is only the chat prefix.
        self.assertEqual(self.store.list_subagent_runs(branch["id"]), [])
        self.assertEqual([m["content"]
                          for m in self.store.list_messages(branch["id"])],
                         ["hello", "hi there"])
        # The source's run transcript stays in the source chat's DB.
        self.assertEqual(
            [m["content"]
             for m in self.store.list_subagent_messages(run["id"])],
            ["run msg"])

    def test_queued_messages_never_copied(self):
        self.store.enqueue(self.source, "queued text")
        self.assertEqual(self.store.queued_count(self.source), 1)
        branch = self._branch(2)
        self.assertEqual(self.store.queued_count(branch["id"]), 0)
        self.assertEqual(self.store.list_queued(branch["id"]), [])
        # The source keeps its queue.
        self.assertEqual([q["text"]
                          for q in self.store.list_queued(self.source)],
                         ["queued text"])

    def test_stop_flag_not_copied(self):
        self.store.set_stop_flag(self.source)
        self.assertTrue(self.store.is_stop_set(self.source))
        branch = self._branch(2)
        self.assertFalse(self.store.is_stop_set(branch["id"]))

    def test_subagent_run_rows_not_copied(self):
        run = self.store.create_subagent_run(self.source, "brief")
        branch = self._branch(2)
        self.assertEqual(self.store.list_subagent_runs(self.source),
                         [run])
        self.assertEqual(self.store.list_subagent_runs(branch["id"]), [])
        self.assertEqual(self.store.list_running_subagent_runs(),
                         [run])

    def test_source_untouched_after_branch(self):
        self._branch(2)
        self.assertEqual(
            [m["content"] for m in self.store.list_messages(self.source)],
            ["hello", "hi there"])
        self.assertEqual(self.store.get_chat(self.source)["title"],
                         "Source")


class BranchCatalogueRowTests(ChatTemplateMixin, unittest.TestCase):
    """The new catalogue row: title/classified/scoped_root/position."""

    def setUp(self):
        super().setUp()
        self.source = self.store.create_chat("Source")["id"]
        self.store.add_message(self.source, "user", "hello")

    def test_title_is_prefixed_branch_label(self):
        branch = self.store.branch_chat(self.source, 1)
        # Prefix, not suffix: chat-list truncation hides suffixes.
        self.assertEqual(branch["title"], "Branch: Source")
        listed = {c["id"]: c for c in self.store.list_chats()}
        self.assertEqual(listed[branch["id"]]["title"], "Branch: Source")

    def test_classified_set_so_classifier_never_renames(self):
        branch = self.store.branch_chat(self.source, 1)
        self.assertTrue(self.store.is_classified(branch["id"]))
        self.assertFalse(self.store.claim_classification(branch["id"]))
        # The source keeps its own guard state.
        self.assertFalse(self.store.is_classified(self.source))

    def test_scoped_root_copied_from_source(self):
        # The workspace-scope mixin owns scoped_root; set it directly
        # so this test does not depend on that mixin's resolution.
        with self.store._catalogue() as conn:
            conn.execute("UPDATE chats SET scoped_root = ? WHERE id = ?",
                         ("/tmp/scope", self.source))
        branch = self.store.branch_chat(self.source, 1)
        self.assertEqual(self.store.get_chat(branch["id"])["scoped_root"],
                         "/tmp/scope")

    def test_position_appends_at_end_and_status_live(self):
        self.store.create_chat("One")
        self.store.create_chat("Two")
        before = [c["position"]
                  for c in sorted(self.store.list_chats(),
                                  key=lambda c: c["position"])]
        branch = self.store.branch_chat(self.source, 1)
        self.assertGreater(branch["position"], max(before))
        self.assertEqual(self.store.get_chat(branch["id"])["status"], "live")
        self.assertIn(branch["id"], [c["id"] for c in
                                     self.store.list_chats()])

    def test_unknown_source_raises(self):
        with self.assertRaises(ChatNotFoundError):
            self.store.branch_chat("no-such-chat", 1)

    def test_error_is_value_error_subclass(self):
        self.assertTrue(issubclass(BranchCutInvalidError, ValueError))
        # The mixin's title prefix is a class attribute.
        self.assertEqual(BranchOperations.BRANCH_TITLE_PREFIX, "Branch: ")


class BranchCompactionCoverageTests(ChatTemplateMixin, unittest.TestCase):
    """The id-coverage rule for chat compaction rows."""

    def setUp(self):
        super().setUp()
        self.chat = self.store.create_chat("A")["id"]
        # seq 1-2: tool group call-a (announced, then answered).
        self.store.add_message(self.chat, "user", "do it")
        self.store.add_message(self.chat, "assistant", "",
                               tool_calls=_tool_calls(("read", "call-a")))
        self.store.add_message(self.chat, "tool", "result a",
                               tool_call_id="call-a")
        # seq 4: a second tool group call-b, announced and answered.
        self.store.add_message(self.chat, "assistant", "",
                               tool_calls=_tool_calls(("read", "call-b")))
        self.store.add_message(self.chat, "tool", "result b",
                               tool_call_id="call-b")
        # seq 6-7: a third group call-c, only announced by seq 7.
        self.store.add_message(self.chat, "assistant", "",
                               tool_calls=_tool_calls(("read", "call-c")))
        self.store.add_message(self.chat, "tool", "result c",
                               tool_call_id="call-c")

    def test_compaction_with_pre_cut_ids_copies(self):
        # Cut at seq 5: results for call-a and call-b are in the
        # prefix; a compaction recorded BEFORE the cut referencing
        # them copies.
        self.store.record_compaction(self.chat, ["call-a", "call-b"],
                                     "early context")
        branch = self.store.branch_chat(self.chat, 5)
        covered = self.store.list_compactions(branch["id"])
        self.assertEqual([c["summary"] for c in covered], ["early context"])
        self.assertEqual(covered[0]["tool_call_ids"], ["call-a", "call-b"])

    def test_compaction_referencing_post_cut_id_left_behind(self):
        # Cut at seq 3: only call-a's result is in the prefix; a
        # compaction referencing call-b (result after the cut) stays.
        self.store.record_compaction(self.chat, ["call-a", "call-b"],
                                     "early context")
        branch = self.store.branch_chat(self.chat, 3)
        self.assertEqual(self.store.list_compactions(branch["id"]), [])
        # The source keeps its compaction.
        self.assertEqual(len(self.store.list_compactions(self.chat)), 1)

    def test_compaction_recorded_after_cut_with_pre_cut_ids_copies(self):
        # A compaction recorded AFTER the cut still copies when every
        # id it references has its result in the prefix (the rule is
        # id coverage, not position). Cut at seq 3; the compaction
        # is recorded now (after all 7 messages exist) but only
        # references call-a.
        self.store.record_compaction(self.chat, ["call-a"], "late record")
        branch = self.store.branch_chat(self.chat, 3)
        covered = self.store.list_compactions(branch["id"])
        self.assertEqual([c["summary"] for c in covered], ["late record"])

    def test_empty_id_list_covers_trivially(self):
        self.store.record_compaction(self.chat, [], "nothing stripped")
        branch = self.store.branch_chat(self.chat, 1)
        covered = self.store.list_compactions(branch["id"])
        self.assertEqual([c["summary"] for c in covered],
                         ["nothing stripped"])

    def test_run_scoped_compaction_never_copied(self):
        run = self.store.create_subagent_run(self.chat, "brief")
        self.store.record_subagent_compaction(run["id"], ["call-a"],
                                              "run summary")
        self.store.record_compaction(self.chat, ["call-a"], "chat summary")
        branch = self.store.branch_chat(self.chat, 3)
        self.assertEqual([c["summary"]
                          for c in self.store.list_compactions(branch["id"])],
                         ["chat summary"])


class BranchCutRejectionTests(ChatTemplateMixin, unittest.TestCase):
    """Cut-validity rejection: dangling parkable and straddling cuts."""

    def setUp(self):
        super().setUp()
        self.chat = self.store.create_chat("A")["id"]

    def _announce(self, name, call_id):
        return self.store.add_message(self.chat, "assistant", "",
                                      tool_calls=_tool_calls(
                                          (name, call_id)))

    def test_dangling_parkable_subagent_at_cut_rejected(self):
        self.store.add_message(self.chat, "user", "spawn")
        self._announce("subagent", "call-s")
        # The cut lands between the announce and its (never-landed)
        # result: the prefix ends inside the dangling window.
        with self.assertRaises(BranchCutInvalidError) as ctx:
            self.store.branch_chat(self.chat, 2)
        self.assertIn("call-s", str(ctx.exception))
        self.assertIn(self.chat, str(ctx.exception))

    def test_dangling_parkable_watch_at_cut_rejected(self):
        self._announce("goal_watch", "call-w")
        with self.assertRaises(BranchCutInvalidError):
            self.store.branch_chat(self.chat, 1)
        self._announce("feature_watch", "call-fw")
        with self.assertRaises(BranchCutInvalidError):
            self.store.branch_chat(self.chat, 2)

    def test_dangling_parkable_ok_once_result_lands(self):
        self._announce("goal_watch", "call-w")
        self.store.add_message(self.chat, "tool", "watch fired",
                               tool_call_id="call-w")
        # The result is now in the prefix: a clean branch.
        branch = self.store.branch_chat(self.chat, 2)
        self.assertEqual(len(self.store.list_messages(branch["id"])), 2)

    def test_dangling_non_parkable_call_also_rejected(self):
        # The straddle rule covers EVERY announced call, parkable or
        # not: a normal tool call whose result lands after the cut
        # would ship an orphan tool_calls entry.
        self._announce("read_file", "call-r")
        with self.assertRaises(BranchCutInvalidError) as ctx:
            self.store.branch_chat(self.chat, 1)
        self.assertIn("call-r", str(ctx.exception))

    def test_group_straddled_mid_results_rejected(self):
        # One assistant announcing two calls, only the first result
        # kept: the cut lands between the two results, dropping m2's.
        self.store.add_message(self.chat, "assistant", "",
                               tool_calls=_tool_calls(
                                   ("read_file", "m1"),
                                   ("read_file", "m2")))
        self.store.add_message(self.chat, "tool", "r1", tool_call_id="m1")
        with self.assertRaises(BranchCutInvalidError) as ctx:
            self.store.branch_chat(self.chat, 2)
        self.assertIn("m2", str(ctx.exception))

    def test_tool_result_kept_whose_announcer_dropped_rejected(self):
        # A tool-result row whose announcing assistant is after the
        # cut cannot happen under seq ordering, but a persisted
        # out-of-order row must still be guarded: insert a tool
        # result at a low seq whose announcer sits above the cut.
        self.store.add_message(self.chat, "user", "hello")
        with self.store._connect_chat(self.chat) as conn:
            conn.execute(
                "INSERT INTO messages (seq, role, content, tool_call_id, "
                "created) VALUES (2, 'tool', 'stray', 'call-x', 0.0)")
            conn.commit()
        self._announce("read_file", "call-x")  # seq 3
        with self.assertRaises(BranchCutInvalidError) as ctx:
            self.store.branch_chat(self.chat, 2)
        self.assertIn("call-x", str(ctx.exception))

    def test_cut_below_dangling_window_while_parked_works(self):
        # Settled policy: validation is per-cut-point ONLY. The source
        # chat being parked (a dangling watch call above the cut) must
        # never refuse a branch at an earlier, safe message.
        self.store.add_message(self.chat, "user", "first")   # 1
        self.store.add_message(self.chat, "assistant", "ok")  # 2
        self._announce("goal_watch", "call-w")               # 3 (dangles)
        branch = self.store.branch_chat(self.chat, 2)
        self.assertEqual([m["content"]
                          for m in self.store.list_messages(branch["id"])],
                         ["first", "ok"])

    def test_branch_while_source_has_running_activity_works(self):
        # Settled policy: a live/running source (running turn, running
        # subagent run) never blocks a branch whose cut is below the
        # live activity. The running run's transcript rows are above
        # the cut and run-scoped anyway.
        self.store.add_message(self.chat, "user", "first")   # 1
        self.store.add_message(self.chat, "assistant", "ok")  # 2
        run = self.store.create_subagent_run(self.chat, "live")
        self.store.append_subagent_message(run["id"], "user", "task")
        self._announce("subagent", "call-live")             # 3 (parks)
        branch = self.store.branch_chat(self.chat, 2)
        self.assertEqual(self.store.list_running_subagent_runs(), [run])
        self.assertEqual(
            [m["content"] for m in self.store.list_messages(branch["id"])],
            ["first", "ok"])
        self.assertEqual(self.store.list_subagent_runs(branch["id"]), [])

    def test_empty_prefix_rejected(self):
        # No messages at all: at_seq below the first message.
        with self.assertRaises(BranchCutInvalidError):
            self.store.branch_chat(self.chat, 0)
        with self.assertRaises(BranchCutInvalidError):
            self.store.branch_chat(self.chat, -3)

    def test_rejection_leaves_no_branch_behind(self):
        self._announce("goal_watch", "call-w")
        with self.assertRaises(BranchCutInvalidError):
            self.store.branch_chat(self.chat, 1)
        # Only the source chat exists.
        self.assertEqual(len(self.store.list_chats()), 1)


class BranchSqliteSequenceTests(ChatTemplateMixin, unittest.TestCase):
    """sqlite_sequence bumping: explicit-PK inserts continue cleanly."""

    def test_sequence_continues_after_verbatim_copy(self):
        chat = self.store.create_chat("A")["id"]
        self.store.add_message(chat, "user", "a")   # 1
        self.store.add_message(chat, "user", "b")   # 2
        self.store.add_message(chat, "user", "c")   # 3
        branch = self.store.branch_chat(chat, 2)
        # The AUTOINCREMENT sequence in the branch's DB was bumped to
        # MAX(seq) = 2 by the verbatim copy; the next insert is 3.
        message = self.store.add_message(branch["id"], "user", "d")
        self.assertEqual(message["seq"], 3)
        conn = inspect_connect(chat_db_path(branch["id"],
                                            self.store.directory))
        try:
            row = conn.execute(
                "SELECT seq FROM sqlite_sequence WHERE name = 'messages'"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row[0], 3)


if __name__ == "__main__":
    unittest.main()
