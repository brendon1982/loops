# Data-directory relocation: procedure and tooling

How to move a RalphMan data dir (board.db, chats catalogue, goal
databases, settings, logs, the `.ralph` export tree) to an arbitrary
location. Tooling: `tools/relocate_data.py`. Validated end to end on
copies (evidence at the bottom of this doc) — the live data dir is
never touched by the tooling or its tests; the actual move is a manual
user step.

## Why relocation works

Every persisted path resolves relative to the data location at read
time (decision 10; derivation table in `docs/paths-derivation.md`):

- `cards.goal_db` is a **hint**, not an authority — the canonical path
  is re-derived from the card id under the *current* data dir
  (resolve-at-read).
- `features.worktree_path` re-derives from the feature id under the
  current worktree root when the stored path is dead.
- `chats.scoped_root` cannot be re-derived (user-supplied scope), so a
  moved scope degrades to the server default per turn, logged at debug
  — by design, not a failure.
- The `.ralph` export tree, settings, and log paths all derive from the
  data location.

So: move the folder, relaunch with `--data-dir <new location>`, and
all state survives.

## Preconditions

1. **Stop the server.** `data_dir_lock` allows one writer per data dir,
   and the relocation tool refuses to run against a live one (it holds
   the OS lock over `server.lock`; the check dies with the process).
2. Locate the current data dir. Historically this was the transitional
   setup `<source checkout>/ralphman/data/` (gitignored); since the
   relocation completed (2026-12-19) the live data dir lives outside
   the source tree — check the registry entry's declared data location
   (`00-status.md`) for where it is now.

## Procedure

1. **Stop the server** (close the launcher window / stop the process).
   Confirm no python `server.py` remains for that data dir.
2. **Dry-run first** — prints the full plan, touches nothing:

   ```
   python tools/relocate_data.py --source <old data dir> --target <new location> --dry-run
   ```

   Review the plan: everything in the data dir is carried (board.db,
   the instance-suffixed chats catalogue, `settings-<instance>.json`,
   `goals/`, the `.ralph` tree, browser artifacts, the registry);
   `server.lock`/`server.pid` are skipped (they describe a dead
   server) and regenerated on first boot at the new location.

3. **Run the relocation.** Default mode is **copy-verify-remove**:
   copy every entry to the target, verify each copied file by size +
   SHA-256, delete the source entry only after its copy verifies.
   Interrupted or re-run: entries already identical at the target are
   reported and skipped (idempotent). On verification failure the
   source stays intact and the tool exits 1.

   ```
   python tools/relocate_data.py --source <old data dir> --target <new location>
   ```

   `--move` is the real cut-over (rename, or copy+delete across
   devices); it requires an empty or missing target. After a successful
   run the source dir is empty (the lock/pid stamps were removed from
   it too) and can be deleted.

4. **Relaunch from the dist** with the new location:

   ```
   python <dist>\ralphman\server.py --data-dir <new location> --root <source checkout> [--instance <name>] [--worktree-root <dir>]
   ```

   Keep the same `--instance` name so the settings/chats/log filenames
   (which carry the instance suffix) are found.

5. **Verify** (all should pass before calling the move done):
   - board loads with the expected cards; a card's goal text opens;
   - chats load;
   - settings load (model etc. unchanged);
   - the Logs view lists the carried runs (`.ralph` tree);
   - a loop goal can run: the coordinator creates the feature
     worktree and a loop run commits in it.

## Disaster recovery and rollback

- **DR backup**: an off-machine backup of the data dir should exist
  before any move (the repo already keeps one — see `00-status.md`).
  Relocation is copy-first, so a failed verify leaves the source
  untouched; but a backup covers the case where the *source* is lost.
- **Rollback**: the operation is symmetric — stop the server, run the
  tool with `--source <new location> --target <old location>
  --dry-run` first, then the real run, and relaunch with `--data-dir`
  pointing back at the old location. Same verification as step 5.
- **Bridge launcher note**: `ralphman-shared-data.cmd` existed only
  because the data dir lived inside the source tree. After the
  relocation it became obsolete and has since been **removed** (the
  control plane is the launch path); the `RALPH_SOURCE_ROOT` env var
  it used to set remains in `source_root.py` for manual/experimental
  use, unchanged.

## Validation evidence

Validated with a throwaway scratch harness (not committed) against a
fixture data dir built with the real stores (`BoardStore`,
`ChatStore`) + settings + `.ralph` run + dead-server stamps, relocated
with the tool, then a scratch server booted with
`--data-dir <relocated> --instance relocateval --root <fixture repo>
--worktree-root <scratch>` on a free port. **Result: PASS (21
checks), zero failures.** Highlights:

| Check | Result |
|---|---|
| Dry-run plan carries board.db / chats catalogue / settings / `.ralph` / `goals`; skips lock+pid; touches nothing | PASS |
| Relocation copies 6 entries, empties the source, does NOT carry `server.lock`/`server.pid` | PASS |
| Server healthy against the relocated data dir; board loads, fixture card present | PASS |
| Card goal text resolves under the relocated dir (stored hint pointed at the dead source dir; resolve-at-read re-derives it) | PASS |
| Chats load (instance-suffixed catalogue); settings load (`model='relocate-val-model'`); Logs view lists `run-alpha` | PASS |
| Coordinator created the feature worktree; loop goal (fake chat, no network) completed in it; loop commit landed on the feature branch; base checkout untouched | PASS |

Example dry-run output (fixture, abbreviated paths):

```
Relocation plan
  source : ...\data
  target : ...\data-relocated
  mode   : DRY RUN — nothing will be touched
  MOVE    .ralph                   4B        (dir)
      COPY    run-alpha/iter-01.jsonl
  MOVE    board.db                 500B      (file)
  MOVE    chats-relocateval.db     150B      (file)
  MOVE    goals                    10B       (dir)
      COPY    goal-x.db
  SKIP   server.lock                  server lock/pid — never carried over
  SKIP   server.pid                   server lock/pid — never carried over
  MOVE    settings-relocateval.json 14B       (file)
  carried: 678B across 5 entries
  note   : server.lock/server.pid are regenerated on first boot at the new
           location; the Logs view (.ralph tree) is carried, not regenerated.
Dry run complete — no files were touched.
```

## Tests

`tools/test_relocate_data.py` (parallel-runner suite): dry-run output
and no-touch semantics, copy-verify-remove idempotence and interrupted
re-run, `--move` cut-over and non-empty-target refusal, live-data-dir
refusal (lock + pid detection), lock/pid never-carried behavior,
path-containment and same-path refusals.
