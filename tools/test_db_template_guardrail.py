#!/usr/bin/env python3
"""Guard: no per-test database re-migration in test files.

Tests that touch a database must get it from the template harnesses
(``ralphman/tests/db_template.py``, ``tools/db_template.py``), which
build the schema once per test *class* and copy the finished database
per test. A module that calls ``paths.configure(`` in test setup, or
constructs a ``BoardStore``/``ChatStore``/``ProgressStore`` directly,
instead of using a template mixin, silently re-runs the migrations for
every single test and the suite regresses.

This guard text-scans the test trees for modules that either needle
appears in and that do not use a template harness mixin, and fails if
any such module is found outside the allowlist below. It is
deliberately text-only: it imports none of the scanned modules and
creates no database, so it stays fast.

Allowlist policy: the allowlist only shrinks. A new entry requires
removing an old one (or landing the templating goal that makes it
unnecessary); never add entries as part of an unrelated change.
Entries exist only where ``paths.configure()`` / the store constructors
are the *subject under test*, so reconfiguration itself — not database
setup — is what the test exercises.

Run with:  python -m unittest tools.test_db_template_guardrail -v
"""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent

#: Test trees scanned for per-test database re-migration. Derived from
#: the sibling raw-connect guard's constant so a tree added later is
#: covered by both guards without duplication (the existing guard keeps
#: defining the list; we only read it).
from tools.test_no_raw_connect import TEST_TREES  # noqa: E402

#: Needle patterns (compiled regexes) that indicate a module touches a
#: database outside the template harnesses.
NEEDLE_PATTERNS = (
    re.compile(r"\bpaths\.configure\("),
    re.compile(r"\bBoardStore\("),
    re.compile(r"\bChatStore\("),
    re.compile(r"\bProgressStore\("),
)

#: Template harness markers: a module that mentions any of these is
#: considered templated (it imports or subclasses a harness mixin).
TEMPLATE_MARKERS = (
    "db_template",
    "BoardTemplateMixin",
    "BoardToolTemplateMixin",
    "ChatTemplateMixin",
    "GoalTemplateMixin",
    "PathsTemplateMixin",
)

#: Files allowed to configure paths / construct stores directly, with
#: the reason. Only modules where the call is the subject under test
#: belong here — never modules where it is incidental setup.
ALLOWLIST = {
    # The seam contract itself: drives a real ``paths.configure()`` on
    # the real paths module (with the store-building seam set) to prove
    # configure() recomputes its paths without building a board store.
    "ralphman/tests/test_db_template.py",
    # ``paths.configure()`` is the subject under test: the snapshot
    # helpers must record and restore every value it mutates, so the
    # module deliberately configures without a harness.
    "ralphman/tests/test_paths_snapshot.py",
    # ``paths.configure()`` (bare and reconfigured) is the subject
    # under test: CLI/server startup configuration semantics.
    "ralphman/tests/test_server_configure.py",
    # Reconfiguration is the subject: instance switching and drain-on-
    # shutdown behaviour require real ``paths.configure()`` runs.
    "ralphman/tests/test_server_shutdown.py",
    # The resume-API test needs the global ``paths`` configuration the
    # chat engine reads at call time; the harness copy is not enough
    # because the engine resolves the catalogue through ``paths``.
    "ralphman/tests/test_chat_resume.py",
    # The ``journal_mode`` seam on ``BoardStore`` is the subject under
    # test: the module deliberately constructs stores to compare WAL
    # (production default) against the explicit throwaway value.
    "ralphman/tests/test_board_journal_mode.py",
    # The ``journal_mode`` seam on ``PipelineEventSink``/``BoardStore``
    # is the subject under test: constructing the store IS the test.
    "ralphman/tests/test_agent_sinks.py",
    # Flush/seam tests construct ``ChatStore`` directly against a temp
    # catalogue: the store's write/flush behaviour is the subject.
    "ralphman/tests/test_chats_base.py",
    # The coordinator writes through the progress store's
    # round-scoped API; the test reopens a fresh ``ProgressStore`` on
    # the same record file to assert the on-disk round concatenation
    # contract — a second independent store instance is the subject.
    "ralphman/tests/test_coordinator_progress_record.py",
    # Per-test settings plumbing: a throwaway ``ChatStore`` on a temp
    # catalogue carries the settings columns the wiring tests mutate.
    "ralphman/tests/test_provider_wiring.py",
    # Same per-test throwaway ``ChatStore`` pattern: the image-size
    # limit setting is carried through store rows into the engine.
    "ralphman/tests/test_read_image_integration.py",
    # Same per-test throwaway ``ChatStore`` pattern: SSE frame content
    # is read from store rows written by the fake-model turn.
    "ralphman/tests/test_sse.py",
    # Same per-test throwaway ``ChatStore`` pattern: turn history is
    # the subject of the assertions.
    "ralphman/tests/test_turns.py",
    # Settings plumbing through the chat engine: a throwaway board is
    # seeded per test to prove the board_query/board_search limit
    # settings reach execute_tool (the seeding is incidental per-test
    # data, not schema work worth templating).
    "ralphman/tests/test_chat_engine_tools.py",
    # Runner progress-store tests: the fresh per-test ``ProgressStore``
    # on a temp file is the subject (prompt progress injection).
    "ralphman/agent/tests/test_runner_iteration_steps.py",
    "ralphman/agent/tests/test_runner_progress.py",
    "ralphman/agent/tests/test_runner_progress_phase.py",
    # Engine progress-store tests: the goal DB doubles as the progress
    # record; a second store instance on the same file is re-read to
    # assert the prompt section comes from the store.
    "ralphman/loop/tests/test_engine_progress_store.py",
    # Registry wiring test: a throwaway ``ProgressStore`` on the temp
    # workspace is wired into the review registry to prove the
    # ``progress_update`` dispatch path executes against it.
    "tools/test_tools_registries.py",
    # This guard itself: its docstring and needle patterns mention the
    # scanned calls.
    "tools/test_db_template_guardrail.py",
}

FAIL_MESSAGE = (
    "per-test database re-migration detected: this test module "
    "configures paths or constructs a BoardStore/ChatStore/ProgressStore "
    "without a template harness, so the schema is re-created for every "
    "test. Use the template harnesses in ralphman/tests/db_template.py "
    "(BoardTemplateMixin/ChatTemplateMixin/GoalTemplateMixin/"
    "PathsTemplateMixin) or tools/db_template.py "
    "(BoardToolTemplateMixin/PathsTemplateMixin) instead:\n{detail}")


def _code_lines(text):
    """The module's text with full-line comments removed.

    Comments explaining harness usage or store construction are not
    violations; only executable lines carry the needles.
    """
    return [line for line in text.splitlines()
            if not line.lstrip().startswith("#")]


def _scan_texts(sources):
    """Yield ``(relative_path, needles)`` for every violating module.

    ``sources`` is an iterable of ``(relative_path, text)`` pairs; the
    real scan feeds it file contents (see ``_iter_sources``) and the
    synthetic tests feed it strings directly, so the detection logic
    has no filesystem dependency.
    """
    for rel, text in sources:
        code = "\n".join(_code_lines(text))
        if any(marker in code for marker in TEMPLATE_MARKERS):
            continue
        needles = sorted({p.pattern for p in NEEDLE_PATTERNS
                          if p.search(code)})
        if needles:
            yield rel, needles


def _iter_sources():
    """Yield ``(relative_path, text)`` for every scanned test file."""
    for tree in TEST_TREES:
        base = ROOT / tree
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in sorted(filenames):
                if name.startswith("test_") and name.endswith(".py"):
                    path = Path(dirpath) / name
                    rel = path.relative_to(ROOT).as_posix()
                    yield rel, path.read_text(encoding="utf-8")


class DbTemplateGuardrailTest(unittest.TestCase):
    def test_no_per_test_database_remigration(self):
        hits = list(_scan_texts(_iter_sources()))
        offending = [(rel, needles) for rel, needles in hits
                     if rel not in ALLOWLIST]
        if offending:
            detail = "\n".join(
                "%s: %s" % (rel, ", ".join(needles))
                for rel, needles in offending)
            self.fail(FAIL_MESSAGE.format(detail=detail))


class ScannerSyntheticTest(unittest.TestCase):
    """The scanner itself: a synthetic violator is caught, a
    template-using module is accepted, and allowlisted modules pass."""

    def test_violating_module_is_detected(self):
        hits = list(_scan_texts([
            ("tools/test_synthetic_violator.py",
             "from board import BoardStore\n"
             "store = BoardStore(path)\n"),
        ]))
        self.assertEqual(hits, [("tools/test_synthetic_violator.py",
                                 [r"\bBoardStore\("])])

    def test_template_using_module_is_accepted(self):
        hits = list(_scan_texts([
            ("tools/test_synthetic_ok.py",
             "from tools.db_template import BoardToolTemplateMixin\n"
             "class T(BoardToolTemplateMixin, unittest.TestCase): pass\n"),
        ]))
        self.assertEqual(hits, [])

    def test_paths_configure_needle_is_detected(self):
        hits = list(_scan_texts([
            ("ralphman/tests/test_synthetic_configure.py",
             "paths.configure(root=tmpdir)\n"),
        ]))
        self.assertEqual(hits, [("ralphman/tests/test_synthetic_configure.py",
                                 [r"\bpaths\.configure\("])])

    def test_clean_module_is_accepted(self):
        hits = list(_scan_texts([
            ("tools/test_synthetic_clean.py",
             "# no database touches at all\n"),
        ]))
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()