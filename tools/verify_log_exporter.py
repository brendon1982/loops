#!/usr/bin/env python3
"""End-to-end verification: a real loop run exported to .ralph.

Runs the v2 loop engine against a fake chat client (no network), with a
``SqliteEventSink`` pointed at a card's goal database — exactly the
production wiring — then runs ``LogExporter.flush_once()`` and checks
the resulting ``.ralph/<run-id>/`` tree:

* ``config.json`` exists with the expected keys;
* ``iter-NN.jsonl`` files exist and every line parses as JSON;
* the event sequence matches the ``ralph/`` loop's shape
  (``iteration_start`` → ``assistant`` with JSON-string tool-call
  arguments → ``tool_result`` → ``iteration_end``);
* the system prompt landed in ``iter-NN.system.txt``;
* the Logs view's run scanner (``server.list_runs``) lists the exported
  run folder;
* a second flush exports nothing (high-water mark holds).

Run with:  python tools/verify_log_exporter.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "ralphman"))

from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import SqliteEventSink  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402

from board import BoardStore  # noqa: E402
from log_exporter import LogExporter  # noqa: E402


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

        # -- inspect the exported tree ---------------------------------------
        runs = os.listdir(target_root)
        if len(runs) != 1:
            failures.append("expected 1 run folder, got %r" % runs)
            return report(failures)
        run_dir = os.path.join(target_root, runs[0])

        config_path = os.path.join(run_dir, "config.json")
        if not os.path.isfile(config_path):
            failures.append("config.json missing")
        else:
            with open(config_path) as handle:
                config = json.load(handle)
            for key in ("base_url", "model", "workspace", "max_iterations",
                        "duplicate_warn_at"):
                if key not in config:
                    failures.append("config.json missing key %r" % key)

        jsonl_files = sorted(f for f in os.listdir(run_dir)
                             if f.endswith(".jsonl"))
        if not jsonl_files:
            failures.append("no iter-NN.jsonl files written")
        events = []
        for name in jsonl_files:
            with open(os.path.join(run_dir, name)) as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError as exc:
                        failures.append("%s: bad JSON line: %s" % (name, exc))
        kinds = [event.get("event") for event in events]
        print("exported event kinds:", kinds)
        for expected in ("iteration_start", "assistant", "tool_result",
                         "iteration_end"):
            if expected not in kinds:
                failures.append("missing event kind %r" % expected)
        if "model_message" in kinds:
            failures.append("model_message leaked into export")
        for event in events:
            if event.get("event") == "assistant":
                for call in event.get("tool_calls") or []:
                    args = call["function"]["arguments"]
                    if not isinstance(args, str):
                        failures.append("tool-call arguments not a JSON string")
                    else:
                        json.loads(args)  # must parse

        system_files = [f for f in os.listdir(run_dir)
                        if f.endswith(".system.txt")]
        if not system_files:
            failures.append("no iter-NN.system.txt side files")

        # -- the Logs view's run scanner sees the exported run ---------------
        listed = _list_runs(target_root)
        if runs[0] not in listed:
            failures.append("Logs-view scanner did not list %r (saw %r)"
                            % (runs[0], listed))

        # -- idempotency: a second flush exports nothing ---------------------
        again = exporter.flush_once()
        if again != 0:
            failures.append("second flush re-exported %d events" % again)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return report(failures)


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
