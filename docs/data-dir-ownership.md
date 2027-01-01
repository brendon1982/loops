# Data-Dir Ownership: Serving Pages Safely from a Loop Goal

How a loop goal serves a page for visual QA without touching live
server state, based on `src/ralphman/server.py`, `src/ralphman/paths.py`, and
`src/ralphman/data_dir_lock.py`.

> The full data-dir file layout and SQLite/migration conventions live in
> `docs/backend-boundary-contract.md` (§3); this doc stays focused on the
> serving-QA rule and orphan cleanup.

## The rule

A loop goal that needs to serve a page for visual QA must NOT launch
the full `server.py` with default flags.

Booting `python -m ralphman.server` with no arguments opens the **live data
directory** (`src/ralphman/data/`): the board database, the chat
catalogue, the goal databases, `settings.json`, and the server log —
whatever the running instance owns. A second full server pointed at
that directory is a second writer, and two writers on one data dir is
exactly the corruption the system is built to prevent:

- The **data-dir lock** (`src/ralphman/data_dir_lock.py`) enforces one
  server per data directory at startup. It takes an OS-level advisory
  lock (`LockFileEx` on Windows, `fcntl.flock` on POSIX) over
  `server.lock` inside the data dir and stamps `server.pid` with the
  owner's PID and start time. A contended start against a *live*
  holder exits non-zero with an actionable refusal message instead of
  booting, so the second server simply fails to start. (A contended
  start against a *verifiably dead* holder takes over — the lock dies
  with its process, so a crash never wedges the directory.)
- The scheduler **recovery sweep** (`src/ralphman/scheduler/recovery.py`)
  runs on every server startup: it consults liveness evidence to fail
  stranded wip cards from a previous run. A second server booting
  against the live board can therefore mutate the first instance's
  board state even when the lock lets it through.

Before the lock landed, the same default-flag boot did not fail — it
silently corrupted the live board through concurrent writers. The rule
is unchanged; only the failure mode improved.

## Sanctioned options, in order of preference

1. **Full server on an isolated data directory:**

   ```
   python -m ralphman.server --port <free port> --data-dir <temp dir>
   ```

   This is the pattern used successfully by prototype goals (a scratch
   `--data-dir` booted fresh board/chat/goal databases alongside the
   live ones). `--data-dir` relocates every writable artifact —
   databases, settings, log, lock files — so the live instance is
   untouched. The recovery sweep and consumers all run against the
   temp dir.

2. **Full server under an instance name:**

   ```
   python -m ralphman.server --port <free port> --instance <name>
   ```

   `--instance` suffixes the pid/log/settings files, so multiple
   servers can run side by side. Use it when you intentionally want a
   second live-ish instance; it does not by itself isolate the data
   dir unless combined with `--data-dir`.

3. **Static assets only:**

   ```
   python -m http.server --directory <static tree> <free port>
   ```

   For pure HTML/CSS/JS with no server-side behavior (prototypes,
   mock UIs), a plain static file server is enough — no databases, no
   board, nothing to isolate. Prefer the real server options only when
   the page actually exercises server behavior.

## Orphan cleanup: record the PID, kill it before completing

A server started in the background (`nohup python -m ralphman.server ... &`)
outlives the goal that spawned it — the shell exits, the process does
not. Orphan servers hold ports, keep writing to their data dir, and
hold the data-dir lock, which then blocks legitimate boot attempts
until someone notices and kills them.

Goals that spawn a background server must:

- **Record the spawned PID and port** (the progress record or a temp
  file — somewhere later iterations can find it).
- **Kill the server before completing the goal**, even if the QA pass
  failed midway. A failed goal that leaves a server running is worse
  than a failed goal that leaves nothing behind.
- If an orphan is discovered (port occupied, data-dir lock held by a
  dead-but-stamped PID, unexpected `server.lock` owner), kill the
  holder process; the lock itself needs no cleanup — it dies with its
  process.

## Summary

| Need | Do |
| --- | --- |
| Serve the real app for QA | `server.py --port <free> --data-dir <temp>` |
| Second side-by-side instance | `server.py --port <free> --instance <name>` |
| Static HTML/CSS/JS only | `python -m http.server --directory <tree> <port>` |
| Never | `server.py` with default flags inside a goal |
| Always | record the spawned PID/port; kill it before the goal completes |
