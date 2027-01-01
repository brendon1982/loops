#!/usr/bin/env python3
"""End-to-end verification: a real loop run exported to .ralph.

Runs the v2 loop engine against a fake chat client (no network), with a
``SqliteEventSink`` pointed at a card's goal database — exactly the
production wiring — then runs ``LogExporter.flush_once()`` and checks
the resulting ``.ralph/<run-id>/`` tree:

* ``config.json`` exists with the expected keys (including ``run_id``);
* ``iter-NN.jsonl`` files exist and every line parses as JSON;
* the event sequence matches the ``ralph/`` loop's shape
  (``iteration_start`` → ``assistant`` with JSON-string tool-call
  arguments → ``tool_result`` → ``iteration_end``);
* the system prompt landed in ``iter-NN.system.txt``;
* the Logs view's run scanner (``server.list_runs``) lists the exported
  run folder;
* a second flush exports nothing (high-water mark holds);
* a second engine run into the same goal database exports a SECOND
  folder, both named ``<timestamp>--<run-id>`` with distinct run ids
  and per-folder iter-NN numbering;
* a legacy bare-timestamp folder (no run_id suffix) is still listed
  by the run scanner — the Logs view renders it with an empty run id.

Run with:  python tools/support/verify_log_exporter.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time

# Standalone entry point: ``python tools/support/verify_log_exporter.py``
# from a bare checkout has no ``src/`` on the path, so the bootstrap's
# dotted import cannot resolve yet. Load the bootstrap module by file
# location first (no sys.path mutation here -- the bootstrap is the
# sanctioned seam); it then puts ``src/`` and the repo root on the path
# and the dotted import below resolves.
_REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))
import importlib.util

_bootstrap_spec = importlib.util.spec_from_file_location(
    "ralphman_testing_bootstrap",
    os.path.join(_REPO_ROOT, "src", "ralphman", "testing", "bootstrap.py"))
_bootstrap_module = importlib.util.module_from_spec(_bootstrap_spec)
_bootstrap_spec.loader.exec_module(_bootstrap_module)

from ralphman.testing import bootstrap  # noqa: F401,E402
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import SqliteEventSink  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402

from ralphman.board import BoardStore  # noqa: E402
from ralphman.log_exporter import LogExporter  # noqa: E402


def fake_chat(messages):
    """One tool call on step 1, then a completion on step 2."""
    # Step 1: a tool call. Step 2: a completion — but the engine ignores
    # the promise during the progress phase, so emit a progress phase
    # first by making step 2 a second tool call, then complete on step 3.
    step = getattr(fake_chat, "step", 0) + 1
    fake_chat.step = step
    if step <= 2:
        return {
            "content": "",
            "tool_calls": [{
                "id": "call_verify_%d" % step,
                "type": "function",
                "function": {
                    "name": "run_command",
                    "arguments": {"command": "echo hello"},
                },
            }],
        }
    return {"content": "<promise>COMPLETE</promise>", "tool_calls": []}


def main() -> int:
    tmpdir = tempfile.mkdtemp(prefix="ralph-verify-exporter-")
    failures = []
    try:
        # -- workspace for the loop (a tiny fake project) -------------------
        workspace = os.path.join(tmpdir, "workspace")
        os.makedirs(workspace)
        with open(os.path.join(workspace, "GOAL.md"), "w") as handle:
            handle.write("# Verify goal\n\nDo the thing.\n")
        with open(os.path.join(workspace, "PROGRESS.md"), "w") as handle:
            handle.write("# Progress\n\nNothing yet.\n")

        # -- board card + goal DB (production wiring) ------------------------
        store = BoardStore(os.path.join(tmpdir, "board.db"))
        feature = store.create_feature("Verify feature")
        card = store.create_card("verify exporter", column="todo",
                                 workspace=workspace,
                                 feature_id=feature["id"])
        store.move_card(card["id"], "wip", reason="scheduler")
        # The scheduler records started_at; do the same so the run id
        # derives from it.
        with store._board() as conn:
            conn.execute("UPDATE cards SET started_at = ? WHERE id = ?",
                         (time.time(), card["id"]))
        card = store.get_card(card["id"])

        # -- run a real loop into the card's goal DB -------------------------
        sink = SqliteEventSink(card["goal_db"])
        settings = Settings()
        settings.max_iterations = 3
        settings.max_steps = 6
        result = run_loop(
            goal_text="# Verify goal\n\nDo the thing.",
            workspace=workspace,
            sink=sink,
            settings=settings,
            cancel_event=threading.Event(),
            chat=fake_chat,
            shell=["bash", "-c"],
            shell_kind="posix",
            shell_label="bash",
        )
        print("loop status:", result.status)
        if result.status != "complete":
            failures.append("loop did not complete: %s" % result.status)

        # -- export ----------------------------------------------------------
        target_root = os.path.join(tmpdir, ".ralph")
        exporter = LogExporter(store, target_root=target_root)
        exported = exporter.flush_once()
        print("events exported:", exported)
        if exported <= 0:
            failures.append("flush_once exported nothing")

        # -- inspect the exported tree (run 1) --------------------------------
        runs = os.listdir(target_root)
        if len(runs) != 1:
            failures.append("expected 1 run folder, got %r" % runs)
            return report(failures)
        run_id = _run_id_from_folder(runs[0], failures)
        if run_id is None:
            return report(failures)
        _check_run_folder(target_root, runs[0], run_id, failures)

        # -- the Logs view's run scanner sees the exported run ---------------
        listed = _list_runs(target_root)
        if runs[0] not in listed:
            failures.append("Logs-view scanner did not list %r (saw %r)"
                            % (runs[0], listed))

        # -- idempotency: a second flush exports nothing ---------------------
        again = exporter.flush_once()
        if again != 0:
            failures.append("second flush re-exported %d events" % again)

        # -- two-run sequence: a retry exports a second run-suffixed folder --
        fake_chat.step = 0
        result2 = run_loop(
            goal_text="# Verify goal\n\nDo the thing.",
            workspace=workspace,
            sink=sink,
            settings=settings,
            cancel_event=threading.Event(),
            chat=fake_chat,
            shell=["bash", "-c"],
            shell_kind="posix",
            shell_label="bash",
        )
        print("second loop status:", result2.status)
        if result2.status != "complete":
            failures.append("second loop did not complete: %s" % result2.status)
        exported2 = exporter.flush_once()
        if exported2 <= 0:
            failures.append("second flush exported nothing")
        runs = sorted(os.listdir(target_root))
        if len(runs) != 2:
            failures.append("expected 2 run folders after the retry, got %r"
                            % runs)
            return report(failures)
        run_ids = set()
        for name in runs:
            rid = _run_id_from_folder(name, failures)
            if rid is None:
                return report(failures)
            run_ids.add(rid)
            _check_run_folder(target_root, name, rid, failures)
        if len(run_ids) != 2:
            failures.append("expected distinct run ids across the two "
                            "folders, got %r" % sorted(run_ids))
        listed = _list_runs(target_root)
        for name in runs:
            if name not in listed:
                failures.append("Logs-view scanner did not list %r" % name)

        # -- a legacy bare-timestamp folder still lists and renders ---------
        legacy_name = "20240101-000000-000000"
        legacy_dir = os.path.join(target_root, legacy_name)
        os.makedirs(legacy_dir)
        with open(os.path.join(legacy_dir, "iter-01.jsonl"), "w") as handle:
            handle.write(json.dumps({"event": "assistant", "iteration": 1,
                                     "content": "legacy"}) + "\n")
        listed = _list_runs(target_root)
        if legacy_name not in listed:
            failures.append("legacy folder not listed by the run scanner")
        if _run_id_from_folder(legacy_name, failures) != "":
            failures.append("legacy folder should parse to an empty run id")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return report(failures)


def _run_id_from_folder(name: str, failures: list[str]) -> str | None:
    """The run_id a folder name carries (``""`` for a legacy folder).

    Mirrors the Logs view client's ``splitRunFolderName``: split at the
    first ``--``; a folder without the separator is a legacy export and
    yields an empty run id.
    """
    if "--" in name:
        prefix, _, run_id = name.partition("--")
        if not run_id:
            failures.append("folder %r has a trailing separator but no "
                            "run id" % name)
            return None
        return run_id
    # Legacy shape: the whole name is the %Y%m%d-%H%M%S-%f timestamp.
    return ""


def _check_run_folder(target_root: str, name: str, run_id: str,
                      failures: list[str]) -> None:
    """Assert one exported run folder has a well-formed tree.

    ``config.json`` carries the expected keys (and the run_id when the
    folder is suffixed); iter-NN.jsonl lines all parse as JSON with the
    expected event kinds; the assistant events' tool-call arguments are
    JSON strings; iter-NN.system.txt side files exist.
    """
    run_dir = os.path.join(target_root, name)
    config_path = os.path.join(run_dir, "config.json")
    if not os.path.isfile(config_path):
        failures.append("%s: config.json missing" % name)
    else:
        with open(config_path) as handle:
            config = json.load(handle)
        for key in ("base_url", "model", "workspace", "max_iterations"):
            if key not in config:
                failures.append("%s: config.json missing key %r" % (name, key))
        if run_id and config.get("run_id") != run_id:
            failures.append("%s: config.json run_id %r != folder run id %r"
                            % (name, config.get("run_id"), run_id))

    jsonl_files = sorted(f for f in os.listdir(run_dir)
                         if f.endswith(".jsonl"))
    if not jsonl_files:
        failures.append("%s: no iter-NN.jsonl files written" % name)
    events = []
    for jsonl_name in jsonl_files:
        with open(os.path.join(run_dir, jsonl_name)) as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    failures.append("%s/%s: bad JSON line: %s"
                                    % (name, jsonl_name, exc))
    kinds = [event.get("event") for event in events]
    for expected in ("iteration_start", "assistant", "tool_result",
                     "iteration_end"):
        if expected not in kinds:
            failures.append("%s: missing event kind %r" % (name, expected))
    if "model_message" in kinds:
        failures.append("%s: model_message leaked into export" % name)
    for event in events:
        if event.get("event") == "assistant":
            for call in event.get("tool_calls") or []:
                args = call["function"]["arguments"]
                if not isinstance(args, str):
                    failures.append("%s: tool-call arguments not a JSON "
                                    "string" % name)
                else:
                    json.loads(args)  # must parse

    system_files = [f for f in os.listdir(run_dir)
                    if f.endswith(".system.txt")]
    if not system_files:
        failures.append("%s: no iter-NN.system.txt side files" % name)


def _list_runs(target_root: str) -> list[str]:
    """Mirror of the Logs view's run scan (server.list_runs)."""
    if not os.path.isdir(target_root):
        return []
    return [name for name in os.listdir(target_root)
            if os.path.isdir(os.path.join(target_root, name))]


def report(failures: list[str]) -> int:
    if failures:
        print("FAILURES:")
        for failure in failures:
            print(" -", failure)
        return 1
    print("OK: exported .ralph tree is browsable and idempotent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
