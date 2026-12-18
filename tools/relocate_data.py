#!/usr/bin/env python3
"""Relocate a RalphMan data directory to an arbitrary location.

The data directory (board.db, chats catalogue + attachments, goal
databases, settings, server log, the ``.ralph`` export tree, browser
artifacts, the registry) is fully relocatable: every persisted path is
resolved relative to the data location at read time (see
``docs/paths-derivation.md``), so moving the folder and relaunching
the server with ``--data-dir <new location>`` preserves all state.

Modes
-----
* **copy-verify-remove** (default): copy every carried entry to the
  target, verify each copied file by size + SHA-256, and only then
  delete the source entries. Safe to interrupt and re-run: entries
  already identical at the target are reported and skipped.
* ``--move``: the real cut-over — entries are moved (rename, or
  copy+delete across devices). Requires an empty or missing target.
* ``--dry-run``: print the full plan (what moves, what is skipped,
  what is already in place) without touching anything.

Refusals (exit code 1)
----------------------
* The source data dir is **live**: the OS lock over ``server.lock``
  is held (the authoritative signal — it dies with its process), or —
  when no lock file exists — the ``server.pid`` stamp names a
  verifiably alive holder. Stop the server first — two writers on one
  data dir is the corruption the lock exists to prevent.
* Target equals source, or either path contains the other.
* ``--move`` against a non-empty target.

The lock/stamp files (``server.lock``, ``server.pid``) are never
carried over: they describe a dead server, and the new location
regenerates them on first boot. They are also removed from the source
after a successful relocation so the old directory cannot mislead a
later launch.

Run with:  python tools/relocate_data.py --help
The documented end-to-end procedure lives in
``docs/multi-workspace-plan/06-data-relocation.md``.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ralphman import data_dir_lock  # noqa: E402

#: Files that describe a dead (or live) server, never relocated.
NEVER_CARRY = (data_dir_lock.LOCK_FILE_NAME, data_dir_lock.STAMP_FILE_NAME)

#: SHA-256 chunk size for the copy verification.
_HASH_CHUNK = 1024 * 1024


class RelocationError(RuntimeError):
    """Raised for every refusal or failed verification; ``main`` maps
    it to exit code 1 (2 would be reserved for verification failures,
    but both are operational errors — keep one class, one code)."""


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file_obj:
        while True:
            chunk = file_obj.read(_HASH_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _size(path: str) -> int:
    return os.path.getsize(path)


def _entry_size(path: str) -> int:
    """Total byte size of a file or directory tree."""
    if os.path.isfile(path):
        return _size(path)
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            total += _size(os.path.join(root, name))
    return total


def _identical_file(a: str, b: str) -> bool:
    """True when two files have the same size and SHA-256."""
    if _size(a) != _size(b):
        return False
    return _sha256(a) == _sha256(b)


def _walk_files(base: str):
    """Yield relative paths of every file under ``base`` (sorted)."""
    for root, dirs, files in os.walk(base):
        dirs.sort()
        for name in sorted(files):
            full = os.path.join(root, name)
            yield os.path.relpath(full, base).replace(os.sep, "/")


def is_live(source: str, pid_alive_fn=None) -> str | None:
    """Return a refusal reason when ``source`` looks like a live data
    dir, else None.

    The OS lock (``server.lock``) is the authoritative signal and is
    checked first: a live server always holds it, and the lock dies
    with its process — a stale stamp next to a free lock can only mean
    the stamped holder died. (The lock file is only probed when it
    exists — probing must never create files.)

    The pid stamp (``server.pid``) is consulted only when the lock
    file is absent, as a fallback for the contradictory state of a
    stamp without a lock: a recorded holder PID that the liveness
    probe says is alive refuses the relocation.

    ``pid_alive_fn`` is a test seam (see ``data_dir_lock.pid_alive_fn``
    for the production probe).
    """
    if pid_alive_fn is None:
        pid_alive_fn = data_dir_lock.pid_alive_fn
    lock_path = os.path.join(source, data_dir_lock.LOCK_FILE_NAME)
    if os.path.isfile(lock_path):
        try:
            file_obj = data_dir_lock._try_os_lock(lock_path)
        except OSError:
            # On Windows a live holder's lock denies even opening the
            # file; treat any open failure as contention.
            return ("OS lock %s could not be opened (holder may be live)"
                    % lock_path)
        if file_obj is None:
            return ("OS lock %s is held by another process" % lock_path)
        # The lock is free: no server can be operating on this data
        # dir, whatever the stamp says. Not live — stop here.
        data_dir_lock._release_os_lock(file_obj)
        return None
    stamp_path = os.path.join(source, data_dir_lock.STAMP_FILE_NAME)
    if os.path.isfile(stamp_path):
        stamp = data_dir_lock._read_stamp(stamp_path)
        if stamp is not None:
            holder = stamp.get("pid")
            if holder is not None and pid_alive_fn(int(holder)):
                return ("pid stamp %s names PID %d as a live holder"
                        % (stamp_path, holder))
    return None


def _plan_file_action(src: str, dst: str) -> tuple:
    """(action, detail) for one source file against its target path."""
    if not os.path.exists(dst):
        return ("copy", "new at target")
    if _identical_file(src, dst):
        return ("identical", "already in place at target")
    return ("overwrite", "differs at target; will be replaced")


def build_plan(source: str, target: str) -> list:
    """Top-level entries of ``source`` with their planned action.

    Each item is ``{"name", "kind", "size", "action", "detail"}``
    where action is one of ``move`` / ``skip``. Directory entries
    carry a nested file-level plan under ``files`` (list of
    ``(relpath, action, detail)``); the top-level action stays ``move``
    because the entry participates either way.
    """
    plan = []
    for name in sorted(os.listdir(source)):
        src = os.path.join(source, name)
        kind = "dir" if os.path.isdir(src) else "file"
        if name in NEVER_CARRY:
            plan.append({"name": name, "kind": kind, "size": 0,
                         "action": "skip",
                         "detail": "server lock/pid — never carried over"})
            continue
        item = {"name": name, "kind": kind,
                "size": _entry_size(src), "action": "move",
                "detail": ""}
        dst = os.path.join(target, name)
        if kind == "file":
            action, detail = _plan_file_action(src, dst)
            item["detail"] = detail
            if action == "identical":
                item["action"] = "already"
        else:
            files = []
            for relpath in _walk_files(src):
                action, detail = _plan_file_action(
                    os.path.join(src, relpath),
                    os.path.join(target, relpath.replace("/", os.sep)))
                files.append((relpath, action, detail))
            item["files"] = files
        plan.append(item)
    return plan


def _check_paths(source: str, target: str, move: bool) -> None:
    """Path sanity refusals shared by every mode."""
    if not os.path.isdir(source):
        raise RelocationError("source data dir not found: %s" % source)
    if os.path.abspath(source) == os.path.abspath(target):
        raise RelocationError(
            "target equals source (%s); nothing to do" % source)
    # Containment is checked on absolute paths whether or not the
    # target exists yet: creating the target *inside* the source is
    # exactly the recursion the guard exists to prevent.
    src_abs = os.path.abspath(source)
    tgt_abs = os.path.abspath(target)
    if tgt_abs.startswith(src_abs + os.sep):
        raise RelocationError(
            "target %s is inside the source data dir" % target)
    if src_abs.startswith(tgt_abs + os.sep):
        raise RelocationError(
            "source %s is inside the target %s" % (source, target))
    if move and os.path.isdir(target) and os.listdir(target):
        raise RelocationError(
            "--move requires an empty or missing target; %s is not empty"
            % target)


def _copy_verified(src: str, dst: str) -> None:
    """Copy one file and verify it byte-for-byte at the target."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    if not _identical_file(src, dst):
        raise RelocationError(
            "verification failed for %s (copy differs from source)" % dst)


def _execute_copy(source: str, target: str, plan: list) -> dict:
    """Copy-verify-remove: copy every carried entry, verify, delete."""
    copied = skipped = 0
    for item in plan:
        if item["action"] == "skip":
            continue
        src = os.path.join(source, item["name"])
        dst = os.path.join(target, item["name"])
        if item["kind"] == "file":
            if item["action"] == "already":
                skipped += 1
                continue
            _copy_verified(src, dst)
            copied += 1
        else:
            for relpath, action, _detail in item.get("files", []):
                s = os.path.join(src, relpath.replace("/", os.sep))
                d = os.path.join(dst, relpath.replace("/", os.sep))
                if action == "identical":
                    skipped += 1
                    continue
                _copy_verified(s, d)
                copied += 1
    # Verification passed for everything; the source entries are now
    # redundant. Remove them (lock/pid included: they describe a dead
    # server at the old location).
    removed = 0
    for name in sorted(os.listdir(source)):
        shutil.rmtree(os.path.join(source, name)) if os.path.isdir(
            os.path.join(source, name)) else os.remove(
                os.path.join(source, name))
        removed += 1
    return {"copied": copied, "skipped_identical": skipped,
            "removed_entries": removed}


def _execute_move(source: str, target: str, plan: list) -> dict:
    """Cut-over: move every carried entry; never carry lock/pid."""
    os.makedirs(target, exist_ok=True)
    moved = 0
    for item in plan:
        if item["action"] == "skip":
            continue
        src = os.path.join(source, item["name"])
        dst = os.path.join(target, item["name"])
        try:
            os.rename(src, dst)
        except OSError:
            # Cross-device move: rename fails, shutil handles it
            # (copy + delete, source removed only after a full copy).
            shutil.move(src, dst)
        moved += 1
    # Remove the dead-server lock/pid leftovers at the source.
    for name in NEVER_CARRY:
        stale = os.path.join(source, name)
        if os.path.isfile(stale):
            os.remove(stale)
    return {"moved": moved}


def relocate(source: str, target: str, *, move: bool = False,
             dry_run: bool = False, pid_alive_fn=None) -> dict:
    """Plan (and, unless ``dry_run``, perform) the relocation.

    Returns a result dict with the plan, the reason for refusal when
    the dry run found a live source dir (still raises in live modes),
    and the execution summary. Raises :class:`RelocationError` for
    every refusal and verification failure.
    """
    source = os.path.abspath(source)
    target = os.path.abspath(target)
    _check_paths(source, target, move)
    reason = is_live(source, pid_alive_fn)
    if reason:
        raise RelocationError(
            "refusing to relocate a live data dir: %s. "
            "Stop the server first." % reason)
    plan = build_plan(source, target)
    if dry_run:
        return {"plan": plan, "moved_entries": 0, "dry_run": True}
    if move:
        summary = _execute_move(source, target, plan)
    else:
        summary = _execute_copy(source, target, plan)
    summary.update({"plan": plan, "dry_run": False})
    return summary


def _fmt_size(n: int) -> str:
    """Human-readable byte size (B / KB / MB / GB)."""
    if n < 1024:
        return "%dB" % n
    if n < 1024 ** 2:
        return "%.1fKB" % (n / 1024.0)
    if n < 1024 ** 3:
        return "%.1fMB" % (n / 1024.0 ** 2)
    return "%.1fGB" % (n / 1024.0 ** 3)


def print_plan(source: str, target: str, plan: list, *, dry_run: bool,
               move: bool = False) -> None:
    mode = ("DRY RUN — nothing will be touched" if dry_run
            else ("move (cut-over)" if move else "copy-verify-remove"))
    print("Relocation plan")
    print("  source : %s" % source)
    print("  target : %s" % target)
    print("  mode   : %s" % mode)
    total = 0
    for item in plan:
        if item["action"] == "skip":
            print("  SKIP   %-28s %s" % (item["name"], item["detail"]))
            continue
        if item["action"] == "already":
            print("  IN-PLACE %-24s %s" % (item["name"], item["detail"]))
            continue
        total += item["size"]
        suffix = " (%s)" % item["kind"]
        print("  %-7s %-24s %-8s %s" % ("MOVE", item["name"],
                                        _fmt_size(item["size"]), suffix))
        for relpath, action, _detail in item.get("files", []):
            if action != "identical":
                print("      %-7s %s" % (action.upper(), relpath))
    print("  carried: %s across %d entries" % (_fmt_size(total),
                                               len([p for p in plan
                                                    if p["action"]
                                                    in ("move", "already")])))
    print("  note   : server.lock/server.pid are regenerated on first "
          "boot at the new location; the Logs view (.ralph tree) is "
          "carried, not regenerated.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Relocate a RalphMan data directory (see "
                    "docs/multi-workspace-plan/06-data-relocation.md).")
    parser.add_argument("--source", required=True,
                        help="current data directory")
    parser.add_argument("--target", required=True,
                        help="destination location (created if needed)")
    parser.add_argument("--move", action="store_true",
                        help="real cut-over (rename); default is "
                             "copy-verify-remove")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the plan without touching anything")
    args = parser.parse_args(argv)
    try:
        result = relocate(args.source, args.target, move=args.move,
                          dry_run=args.dry_run)
    except RelocationError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1
    print_plan(args.source, args.target, result["plan"],
               dry_run=args.dry_run, move=args.move)
    if args.dry_run:
        print("Dry run complete — no files were touched.")
        return 0
    if args.move:
        print("Moved %d entries to %s" % (result["moved"], args.target))
    else:
        print("Copied %d files (%d already in place); removed %d source "
              "entries. Source dir %s is now empty and can be deleted."
              % (result["copied"], result["skipped_identical"],
                 result["removed_entries"], args.source))
    print("Relaunch the server with: --data-dir %s" % args.target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
