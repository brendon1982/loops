# Workspace isolation — planning notes for the multi-workspace feature

The overall multi-workspace plan (topology, vocabulary, phases) lives in
the `multi-workspace-plan/` folder (start at its `README.md`); this doc
is the isolation-specific analysis that fed into Phase 2.

These are findings and design concerns captured after a live incident
(the browser heal-diagnostics work, December 2026), recorded here so
the workspace feature does not have to re-derive them. The short
version: **the kill vector we just fixed is console-scoped, not
codebase-scoped, so it will recur across workspaces unless console
topology is treated as an isolation boundary.**

The underlying mechanism is documented in
`windows-os-kill-pitfall.md`; this doc is about what happens when
that mechanism meets *many* concurrently-running code bases.

## The problem, restated for the multi-workspace world

A single benign `os.kill(pid, 0)` liveness probe on Windows emits a
`CTRL_C_EVENT` console broadcast. That broadcast reaches **every
process attached to the caller's console** — and the console does not
care which repository, workspace, or feature the calling code belongs
to. The loop engine spawns `run_command` shells as descendants of the
server process, so those shells inherit the server's console, and a
probe from any of them can take the server (and every other loop on
that console) down gracefully-but-unexpectedly.

That is survivable with one server and one loop. It stops being
survivable the moment workspaces exist.

## Blast radius grows with workspace count

| Topology | Consoles | Consequence of one stray probe |
|---|---|---|
| Today: 1 server + 1 loop | 1 shared | server + that loop die |
| N workspaces, all spawned by the server | 1 shared | server + **all N loops** die |
| N workspaces, each detached | N independent | only the originating workspace's processes feel it |

Three ways the risk surface widens when workspaces land:

1. **More processes, more accidental sharers.** Every workspace loop
   spawned through the server inherits the same console. Any of them
   running a POSIX-style liveness probe or signalling a spawned
   subprocess broadcasts into a console shared by everyone.
2. **Cross-workspace cascade.** A liveness check in workspace B's test
   suite can kill the server *and* workspace A's in-flight loop. The
   failure looks unrelated to its cause — exactly the confusion that
   made tonight's investigation expensive.
3. **The pattern is easy to reintroduce.** `os.kill(pid, 0)` is the
   idiomatic "is this process alive?" in POSIX-flavored Python. The fix
   in `connhealth.py` patched one call site; the *pattern* will recur
   in any workspace that hand-rolls its own probe.

## What limits the exposure (and what does not)

Limits it:

- The broadcast only reaches processes on the **same console**. A
  loop launched detached (its own console / process group) cannot
  touch the server.
- The server's graceful handler makes the worst case a clean
  shutdown — recoverable, disruptive, not corrupting.
- The whole issue is Windows-specific; on POSIX the signal-0 probe is
  genuinely safe.

Does **not** limit it:

- Repository or feature boundaries — the console ignores them.
- The agent's intent — a well-meaning liveness check is sufficient.
- "It worked in the other workspace" — topology, not code, decides.

## Recommendations for the workspace feature

1. **Per-workspace console / process-group isolation.** Launch each
   workspace's loop (and its long-lived children) detached —
   `CREATE_NEW_PROCESS_GROUP`, a separate window, or equivalent — so a
   Ctrl-C broadcast in one workspace cannot cascade to the server or
   to other workspaces. This is the structural fix; everything below
   is defense in depth.

2. **Promote the read-only probe to a shared utility.** The
   platform-branched `pid_is_alive` pattern in
   `src/ralphman/browser/connhealth.py` (Windows → read-only
   `OpenProcess`/`GetExitCodeProcess`; POSIX → signal-0 probe, chosen
   *before* any signal call) should become the house standard — a
   shared helper, not a hand-rolled one-off. Every workspace should
   import it rather than reinvent the probe.

3. **Add a mechanical guard.** Same class as the existing
   process-hygiene rule in the loop prompt: flag `os.kill(<pid>, 0)`
   (or any `os.kill` on a Windows-reachable path) in review. A semgrep
   rule with fixtures fits the repo's convention — prose is forgotten
   mid-context; a failing rule is not.

4. **Extend the launcher diagnostic to every workspace.** The
   `ralphman-launch.log` wrapper (timestamped launch line + exit-code
   line + captured `^C` traceback) is what made tonight's root cause
   findable. Each workspace launcher should produce the same artifact:
   a launch line with no matching exit line is the signature of a hard
   external kill; a `KeyboardInterrupt`/`^C` traceback is the
   signature of a console broadcast.

## Acceptance sketch for whoever builds this

A workspace-isolation story is done when:

- A workspace loop can be killed (cleanly or by signal) without
  affecting the server or any other workspace's loop.
- No workspace-reachable code path calls `os.kill` for liveness; the
  shared read-only helper is the only probe, and a guard test/rule
  enforces it.
- Every workspace launcher writes a launch/exit log in the
  `ralphman-launch.log` format, so an unexplained death is always
  diagnosable from one file.