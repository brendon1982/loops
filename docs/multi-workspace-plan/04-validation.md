# Phase 5.5 — End-to-End Validation from a Dist-Launched Server

Validation of the Phase 5 feature-worktree lifecycle, run end to end
against a **dist artifact** server on a scratch instance with a stubbed
model boundary. The model is irrelevant to this validation (the point
is the worktree plumbing), so the fake model boundary returns one
tool call and then the completion promise.

**Result: all 7 checks passed.** Scenario, evidence, and deviations
below. No repository code was changed by the validation; the only
dist-side mutation (a temporary model stub) was reverted and
diff-verified before teardown.

## Setup

- Server: `dist/ralphman/server.py` launched with
  `--root <scratch fixture repo> --data-dir <scratch data dir>
  --worktree-root <scratch worktrees dir> --instance p55val --port 8731`.
  No `RALPH_SOURCE_ROOT` was set, so the worktree base resolved to the
  `--root` fixture — exactly the documented resolution rule.
- Workspace base: a throwaway git fixture repo (single commit
  `8e66e69 initial fixture commit` on `master`), not the live checkout.
- Model boundary: a stub loaded via `PYTHONPATH` sitecustomize that
  (a) patches `ralphman.loop.api.chat` in-process and (b) appends an
  idempotent source-shadow block to the dist `api.py` so fresh imports
  also get the fake. Call #1 returns a `run_command` tool call whose
  command is
  `cd "<worktree path>" && git commit --allow-empty -m "P55-STUB-COMMIT"`;
  calls #2+ return `<promise>COMPLETE</promise>`. The engine executes
  the tool call itself (steps.py `execute_calls` → `execute_tool` with
  `workspace=state.workspace`), which is what makes the commit-location
  assertion meaningful.
- Harness: a single scripted Python program (stdlib urllib) driving
  the board API and asserting each lifecycle step; it fails fast and
  prints a per-check summary.

## Scenario and evidence

| # | Check | Evidence |
|---|-------|----------|
| 1 | health + scheduler/coordinator start | `GET /api/health` 200; `POST /api/system/start` → `{"ok": true, "message": "Scheduler started. Coordinator started."}` |
| 2 | feature + two goal cards; card1 → todo | `POST /api/board/features` 201 (`6658b492…`); two cards 201; move to `todo` accepted; scheduler picked card1 up within ~13s |
| 3 | worktree triple persisted on first-goal-wip | Feature row gained `worktree_path=C:\…\worktrees\feature\6658b492…`, `branch=feature/6658b492…`, `base_sha=8e66e6960c…` (= fixture HEAD, full sha). Dir existed; `git worktree list` registered it. Server log: `ralphman.worktree: created worktree at … for branch feature/6658b492…` |
| 4 | loop commit lands on the feature branch, in the worktree | Stub log: `call 1 -> run_command: cd "<worktree>" && git commit --allow-empty -m "P55-STUB-COMMIT"`; card1 reached `done`; `git log feature/6658b492…` shows `b12e1d3 P55-STUB-COMMIT` on top of `8e66e69`; fixture `master` still at `8e66e69` — **no commit touched the base checkout** |
| 5 | completion does NOT remove the worktree | After card1 done and the feature still present, the worktree dir and row triple were intact (explicit-only cleanup; no removal logged between completion and step 7) |
| 6 | second goal: re-entry safety | card2 moved to `todo`; after 15s the triple was unchanged and `git worktree list` still showed exactly one feature entry — no second worktree |
| 7 | explicit removal | `POST /api/board/features/<id>/worktree/remove` → 200 `{"ok": true, "message": "Worktree removed."}`; worktree dir gone; `git worktree list` fixture-only; row triple cleared (`worktree_path`/`branch`/`base_sha` all null). Server log: `ralphman.worktree: removed worktree at …` |

Key log excerpts (scratch instance):

```
INFO ralphman.worktree: created worktree at <scratch>\worktrees\feature\6658b492… for branch feature/6658b492…
INFO ralphman.coordinator: coordinator: feature 6658b492… worktree created at <scratch>\worktrees\feature\6658b492… (branch feature/6658b492…, base <scratch>\fixture)
INFO ralphman.worktree: removed worktree at <scratch>\worktrees\feature\6658b492…
INFO ralphman.coordinator: coordinator: feature 6658b492… worktree removed (<scratch>\worktrees\feature\6658b492…)
```

Stub model-boundary log (fake model, no network):

```
chat call #1 (model='' provider='openai-compatible')
call 1 -> run_command: cd "<worktree>" && git commit --allow-empty -m "P55-STUB-COMMIT"
chat call #2 … call 2 -> COMPLETE promise
```

Git state after the run (removal is explicit-path only, so the branch
survives — documented behavior):

```
$ git worktree list
C:/…/.scratch-p55/fixture 8e66e69 [master]
$ git log --oneline --all
b12e1d3 P55-STUB-COMMIT        <- on feature/6658b492… only
8e66e69 initial fixture commit <- master, untouched
```

## Deviations and notes

1. **Real-model runs accidentally preceded the scripted run.** Earlier
   exploratory runs against the same scratch setup used a real model
   call path; those runs also showed commits landing only on the
   feature branch with the base checkout untouched. The scripted
   stub run above is the authoritative pass, but the real-model
   behavior was incidentally observed to agree.
2. **Stub mechanism.** A `sys.meta_path` import hook proved unreliable
   in the dist interpreter, so the stub combines an in-process patch
   with an idempotent source-shadow append to `api.py`. The shadow was
   reverted from the pristine checkout copy and diff-verified at
   teardown; the launcher semantics (`ralphman.cmd` quoting fix) were
   not touched.
3. **Feature status vocabulary.** Features use `draft|running|complete|attention`
   (board columns are separate); the harness creates the feature with
   `status: "running"`. An earlier harness draft used `backlog` and
   was rejected 400 by the API — harness artifact, not a defect.
4. **Harness path-separator bug (earlier iteration).** A prior
   scripted run failed at the commit-location check due to an
   over-escaped path comparison in the harness itself
   (`replace("\\\\", "/")` instead of a single backslash). That was a
   harness artifact, not a Phase 5 defect; the corrected harness is
   the run recorded above.
5. **Cleanup verification.** The scratch server process was killed by
   PID; no `873x` listeners remained; the scratch directory (fixture,
   data, worktrees, stub, harness) was removed entirely; `git status`
   in the repo is clean apart from this document.

## Conclusion

The Phase 5 worktree lifecycle behaves as designed under a
dist-launched server: creation on first-goal-wip with the triple
persisted on the feature row, loop workspace resolving to the feature
worktree (commits land there and nowhere else), re-entry safety for
subsequent goals, no automatic removal on completion, and a clean
explicit removal path.
