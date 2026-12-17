"""Loop history (.ralph) helpers.

Sections extracted from ``server.py``: the loop
history helpers (run folders and iteration files under .ralph). All paths
are read through ``paths`` (attribute access, so ``configure()`` is always
honoured).
"""

from __future__ import annotations

import json
import os
import re
import sys
from urllib.parse import unquote

import paths

# The shared token-usage helper lives in the workspace root (the parent
# of ralphman/); make it importable when the server runs with ralphman/
# itself on sys.path (same pattern as ralphman/chat_engine.py).
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

from shared.token_usage import accumulate  # noqa: E402

from log_events import canonical_jsonl_event  # noqa: E402

MAX_FILE_SIZE = 1024 * 1024                  # 1 MiB limit for file contents


# --------------------------------------------------------------------------
# Loop history (.ralph) helpers
# --------------------------------------------------------------------------

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*$")
_ITER_RE = re.compile(r"^iter-(\d+)\.(jsonl|system\.txt)$")


def validate_run_id(run_id: str) -> str:
    run_id = (run_id or "").strip()
    if not _RUN_ID_RE.match(run_id) or run_id in (".", ".."):
        raise ValueError("Invalid run id.")
    return run_id


def validate_iteration(iteration: int) -> int:
    if not isinstance(iteration, int) or iteration < 1:
        raise ValueError("Invalid iteration number.")
    return iteration


def list_runs() -> list[dict]:
    """List run folders in .ralph, newest first."""
    if not os.path.isdir(paths.RUNS_DIR):
        return []
    runs = []
    for name in os.listdir(paths.RUNS_DIR):
        path = os.path.join(paths.RUNS_DIR, name)
        if not os.path.isdir(path):
            continue
        iterations = []
        for entry in os.listdir(path):
            m = _ITER_RE.match(entry)
            if m and entry.endswith(".jsonl"):
                iterations.append(int(m.group(1)))
        runs.append({
            "id": name,
            "iterations": sorted(set(iterations)),
            "modified": int(os.path.getmtime(path)),
        })
    runs.sort(key=lambda r: r["id"], reverse=True)
    return runs


def _iteration_tokens(run_dir: str, iteration: int) -> int | None:
    """Sum the assistant events' completion tokens for one iteration.

    Completion-only (matching the engine's iteration-total semantics): the
    sum goes through the shared :func:`shared.token_usage.accumulate`
    helper and reports only ``completion`` — prompt tokens are the
    running context, re-sent on every call, and are never summed. This
    is the same arithmetic the loop engine recorded into
    ``iterations.tokens``, so the Logs screen and the goal DB agree for
    the same iteration.

    Returns ``None`` when no assistant event carries usable usage (runs
    recorded before token usage existed), so the Runs view
    can hide the tokens part entirely instead of showing a misleading
    zero.
    """
    jsonl_path = os.path.join(run_dir, "iter-%02d.jsonl" % iteration)
    if not os.path.isfile(jsonl_path):
        return None
    total = None
    try:
        with open(jsonl_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                total = accumulate(total, event.get("usage"))
    except OSError:
        return None
    return total["completion"] if total is not None else None


def read_run(run_id: str) -> dict:
    """Return run config plus the list of iteration numbers."""
    run_dir = os.path.join(paths.RUNS_DIR, run_id)
    if not os.path.isdir(run_dir):
        raise FileNotFoundError("Run not found: %s" % run_id)
    config = {}
    config_path = os.path.join(run_dir, "config.json")
    if os.path.isfile(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as fh:
                config = json.load(fh)
        except (OSError, ValueError):
            config = {"error": "Could not parse config.json"}
    iterations = []
    for entry in os.listdir(run_dir):
        m = _ITER_RE.match(entry)
        if m and entry.endswith(".jsonl"):
            iterations.append(int(m.group(1)))
    iterations = sorted(set(iterations))
    # Per-iteration token totals (completion-only): summed from the
    # exported assistant events' usage through the
    # shared helper. ``None`` when no usable usage was recorded.
    tokens = {str(n): _iteration_tokens(run_dir, n) for n in iterations}
    return {"id": run_id, "config": config, "iterations": iterations,
            "iteration_tokens": tokens}


def read_run_iteration(run_id: str, iteration: int) -> dict:
    """Return the parsed JSONL events and system prompt for one iteration."""
    run_dir = os.path.join(paths.RUNS_DIR, run_id)
    if not os.path.isdir(run_dir):
        raise FileNotFoundError("Run not found: %s" % run_id)
    jsonl_path = os.path.join(run_dir, "iter-%02d.jsonl" % iteration)
    if not os.path.isfile(jsonl_path):
        raise FileNotFoundError(
            "Iteration %d not found in run %s." % (iteration, run_id))
    events = []
    with open(jsonl_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except ValueError:
                parsed = {"event": "parse_error", "line": line}
            events.append(canonical_jsonl_event(parsed, iteration))
    system_prompt = ""
    system_path = os.path.join(run_dir, "iter-%02d.system.txt" % iteration)
    if os.path.isfile(system_path):
        try:
            with open(system_path, "r", encoding="utf-8") as fh:
                system_prompt = fh.read()
        except OSError:
            system_prompt = ""
    return {"id": run_id, "iteration": iteration, "events": events,
            "system_prompt": system_prompt}


# --------------------------------------------------------------------------
# HTTP route bodies (moved verbatim out of server.py)
# --------------------------------------------------------------------------

def handle_runs_get(handler, path: str, parsed) -> None:
    """Serve GET /api/runs and /api/runs/<id>[/iterations/<n>]."""
    if path == "/api/runs":
        return handler._send_json({"runs": list_runs()})
    if path.startswith("/api/runs/"):
        parts = [p for p in unquote(path[len("/api/runs/"):]).split("/") if p]
        try:
            run_id = validate_run_id(parts[0])
            if len(parts) == 1:
                return handler._send_json(read_run(run_id))
            if len(parts) == 3 and parts[1] == "iterations":
                iteration = validate_iteration(int(parts[2]))
                return handler._send_json(
                    read_run_iteration(run_id, iteration))
            raise ValueError("Not found.")
        except FileNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except (ValueError, IndexError):
            return handler._send_error_json("Not found.", 404)
