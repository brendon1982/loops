"""Goals folder, loop history (.ralph) and feeder log helpers.

Sections extracted from ``server.py`` (goal 11 refactor): the goals
folder helpers (list/read/write/delete/rename of goal files), the loop
history helpers (run folders and iteration files under .ralph), and the
feeder log tail/clear helpers. All paths are read through ``paths``
(attribute access, so ``configure()`` is always honoured).
"""

from __future__ import annotations

import json
import os
import re
import shutil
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

MAX_FILE_SIZE = 1024 * 1024                  # 1 MiB limit for file contents
LOG_TAIL_BYTES = 64 * 1024                   # how much of the log to return


# --------------------------------------------------------------------------
# Goals folder helpers
# --------------------------------------------------------------------------

_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._\-()]*$")


def ensure_goals_dir() -> None:
    os.makedirs(paths.GOALS_DIR, exist_ok=True)


def list_goals() -> list[dict]:
    ensure_goals_dir()
    entries = []
    for name in sorted(os.listdir(paths.GOALS_DIR)):
        path = os.path.join(paths.GOALS_DIR, name)
        if not os.path.isfile(path):
            continue
        stat = os.stat(path)
        entries.append({
            "name": name,
            "size": stat.st_size,
            "modified": int(stat.st_mtime),
        })
    return entries


def validate_name(name: str) -> str:
    """Validate a goal file name. Returns the name or raises ValueError."""
    name = (name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError("Invalid file name.")
    if not _SAFE_NAME_RE.match(name):
        raise ValueError(
            "File name may contain letters, digits, spaces, '.', '_', '-', '(', ')' "
            "and must start with a letter or digit."
        )
    return name


def goal_path(name: str) -> str:
    return os.path.join(paths.GOALS_DIR, name)


def read_goal(name: str) -> dict:
    path = goal_path(name)
    if not os.path.isfile(path):
        raise FileNotFoundError("Goal file not found: %s" % name)
    size = os.path.getsize(path)
    if size > MAX_FILE_SIZE:
        raise ValueError("File too large to display (%d bytes)." % size)
    with open(path, "r", encoding="utf-8") as fh:
        content = fh.read()
    return {"name": name, "size": size, "content": content}


def write_goal(name: str, content: str) -> dict:
    ensure_goals_dir()
    path = goal_path(name)
    data = content.encode("utf-8")
    if len(data) > MAX_FILE_SIZE:
        raise ValueError("File too large to save (%d bytes)." % len(data))
    with open(path, "wb") as fh:
        fh.write(data)
    return {"name": name, "size": len(data)}


def delete_goal(name: str) -> None:
    path = goal_path(name)
    if not os.path.isfile(path):
        raise FileNotFoundError("Goal file not found: %s" % name)
    os.remove(path)


def rename_goal(old: str, new: str) -> dict:
    src = goal_path(old)
    dst = goal_path(new)
    if not os.path.isfile(src):
        raise FileNotFoundError("Goal file not found: %s" % old)
    if os.path.exists(dst):
        raise ValueError("A file named '%s' already exists." % new)
    shutil.move(src, dst)
    return {"name": new}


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

    Completion-only (goal T3, matching the engine's T2 semantics): the
    sum goes through the shared :func:`shared.token_usage.accumulate`
    helper and reports only ``completion`` — prompt tokens are the
    running context, re-sent on every call, and are never summed. This
    is the same arithmetic the loop engine recorded into
    ``iterations.tokens``, so the Logs screen and the goal DB agree for
    the same iteration.

    Returns ``None`` when no assistant event carries usable usage (runs
    recorded before token usage existed, goal 63/65), so the Runs view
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
    # Per-iteration token totals (goal 68, completion-only since goal
    # T3): summed from the exported assistant events' usage through the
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
                events.append(json.loads(line))
            except ValueError:
                events.append({"event": "parse_error", "line": line})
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
# Feeder log helpers
# --------------------------------------------------------------------------

def read_log(offset: int = 0, max_bytes: int = LOG_TAIL_BYTES) -> dict:
    """Return log text starting at byte offset, plus the new offset."""
    try:
        size = os.path.getsize(paths.FEEDER_LOG)
    except OSError:
        return {"offset": 0, "eof": 0, "text": ""}
    if offset > size or offset < 0:
        offset = max(0, size - max_bytes)
    start = max(offset, size - max_bytes)
    with open(paths.FEEDER_LOG, "rb") as fh:
        fh.seek(start)
        data = fh.read(max_bytes)
    return {"offset": start + len(data), "eof": size, "text": data.decode("utf-8", "replace")}


def clear_log() -> None:
    """Truncate the feeder log file so the UI Clear button really clears it."""
    try:
        with open(paths.FEEDER_LOG, "r+b") as fh:
            fh.truncate(0)
    except FileNotFoundError:
        pass


# --------------------------------------------------------------------------
# HTTP route bodies (goal 11 refactor: moved verbatim out of server.py)
# --------------------------------------------------------------------------

def handle_goals_get(handler, path: str, parsed) -> None:
    """Serve GET /api/goals and /api/goals/<name>."""
    if path == "/api/goals":
        return handler._send_json({"goals": list_goals()})
    if path.startswith("/api/goals/"):
        name = unquote(path[len("/api/goals/"):])
        try:
            return handler._send_json(read_goal(name))
        except FileNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)


def handle_goals_post(handler, path: str, parsed) -> None:
    """Serve POST /api/goals."""
    try:
        body = json.loads(handler._read_body() or b"{}")
        name = validate_name(body.get("name", ""))
        content = body.get("content", "")
        if not isinstance(content, str):
            raise ValueError("Content must be a string.")
        return handler._send_json(write_goal(name, content), 201)
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)


def handle_goals_put(handler, path: str, parsed) -> None:
    """Serve PUT /api/goals/<name> (rename or save content)."""
    old = unquote(path[len("/api/goals/"):])
    try:
        body = json.loads(handler._read_body() or b"{}")
        new = validate_name(body.get("name", old))
        if new != old:
            return handler._send_json(rename_goal(old, new))
        content = body.get("content")
        if content is None:
            raise ValueError("Content is required when saving.")
        if not isinstance(content, str):
            raise ValueError("Content must be a string.")
        return handler._send_json(write_goal(old, content))
    except FileNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        return handler._send_error_json(str(exc), 400)


def handle_goals_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/goals/<name>."""
    name = unquote(path[len("/api/goals/"):])
    try:
        delete_goal(name)
        return handler._send_json({"ok": True})
    except FileNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except OSError as exc:
        return handler._send_error_json(str(exc), 500)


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
