# Phase 6.4 — End-to-End Validation: Scope Swap on a Scratch Instance

Validation of the Phase 6 chat workspace-scope feature, run end to end
against a **scratch source-copy** server on a throwaway data dir with a
stubbed model boundary. The model is irrelevant to this validation (the
point is scope resolution), so the stub server scripts one tool call
per chat script step and then returns plain content. Every check
passes; the live server and the live data dir were not touched.

**Result: all 6 checks passed** (plus the catalogue-migration and
per-turn evidence assertions below). Scenario, evidence, and notes
follow. No repository code was changed by the validation.

## Setup

- Server: the repo's `server.py` launched from a throwaway flat copy of
  the source tree (`C:\tmp\ralphman`, diff-verified against the
  checkout before the run) with
  `--host 127.0.0.1 --port 8741 --root C:\tmp-p6val\serverws
  --data-dir C:\tmp-p6val\data --instance p6val`. A launcher wrapper
  forced root-logger DEBUG so the stale-scope fallback debug record
  reaches the server log.
- Scratch directories (all under `C:\tmp-p6val`): `serverws/`
  (the server workspace, contains `server-marker.txt`), `fixture/`
  (the scoped target, `root-marker.txt`), `scoped/` (a directory that
  is deleted mid-run to exercise the stale-scope path), `stub/`,
  `data/`, `logs/`.
- Model boundary: a stub OpenAI-compatible HTTP server on
  `127.0.0.1:8740`, pointed at by `settings-p6val.json`
  (`baseUrl http://127.0.0.1:8740/v1`, `model stub-model`). The stub
  scripts behavior per chat by a `[[P6V:<tag>]]` marker in the user
  text; each scripted tool call fires exactly once per (chat, branch)
  so the engine's tool loop terminates naturally. Every model call is
  logged as one JSON line including the **resolved-workspace note**
  the engine renders into the system message
  ("workspace directory <abs path> (absolute)") — the primary evidence
  of which scope a turn resolved.
- Harness: a single scripted Python program (stdlib urllib) that
  creates chats, POSTs messages, waits for turn completion by polling
  the per-chat SQLite message table (stability-gated), and asserts each
  check against the stub log and the chat/board databases. Both
  spawned processes are killed by PID in a `finally` block; the run
  takes ~20s.

## Scenario and evidence

| # | Check | Evidence |
|---|-------|----------|
| — | catalogue migrated | After boot, `PRAGMA user_version` = 6 on `chats-p6val.db` and the `chats` table has the `scoped_root` column — the append-only migration applies to a fresh scratch catalogue. |
| 1 | default behavior unchanged (NULL scope) | Chat created without scope: turn 1 stub note = `C:\tmp-p6val\serverws`; `run_command` tool result `/c/tmp-p6val/serverws` (pwd + `ls` showing `server-marker.txt`). Turn 2 (`read_file server-marker.txt`) resolved workspace-relative and the tool row contains the marker file content. |
| 2 | scope swap takes effect | `set_workspace_scope` tool call ran and returned `workspace scope set to C:\tmp-p6val\fixture`. Follow-up turn: stub note = `C:\tmp-p6val\fixture`; `run_command` pwd output `/c/tmp-p6val/fixture`. |
| 3 | reset restores default | `set_workspace_scope` with `""` returned `workspace scope reset to the server default (no scoped root)`; next turn's note = `C:\tmp-p6val\serverws` again. |
| 4 | board tools unaffected while scoped | With the chat scoped to the fixture dir, a `board_query` against the scratch board catalogue returned the seeded feature row (`{"id": "7bd93788…", "title": "p6val-seed"}`) while the turn's workspace note stayed `C:\tmp-p6val\fixture` — board resolution is server-scoped and independent of the chat's file scope. |
| 5 | stale scope degrades gracefully | Chat scoped to `C:\tmp-p6val\scoped`, directory deleted, next turn: server process alive, note fell back to `C:\tmp-p6val\serverws`, and the server log carries the debug record (excerpt below). |
| 6 | persistence across restart | Scratch server killed and relaunched on the same data dir; the previously scoped chat's next turn still resolved `C:\tmp-p6val\fixture` — the scope lives on the chat row (`chats.scoped_root`) and is re-read per turn, not held in memory. |

Stale-scope debug record (scratch server log, `--data-dir` log file):

```
DEBUG ralphman.chat_engine.turn: chat 75a61fcd30c0447799f55bf9fdedf227 scope C:\tmp-p6val\scoped no longer exists; falling back to C:\tmp-p6val\serverws
```

Stub-boundary log excerpts (one line per model call; `note` is the
resolved workspace the engine rendered):

```
C1 turn 1  note=C:\tmp-p6val\serverws  tool=run_command     -> exit_code 0, pwd /c/tmp-p6val/serverws
C1 turn 2  note=C:\tmp-p6val\serverws  tool=read_file       -> marker file content
C2 turn 1  note=C:\tmp-p6val\serverws  tool=set_workspace_scope -> workspace scope set to C:\tmp-p6val\fixture
C2 turn 2  note=C:\tmp-p6val\fixture   tool=run_command     -> pwd /c/tmp-p6val/fixture
C2 turn 3  note=C:\tmp-p6val\fixture   tool=board_query     -> p6val-seed row from the scratch board
(restart)
C2 turn 4  note=C:\tmp-p6val\fixture   (persisted across server restart)
C3 turn 1  note=C:\tmp-p6val\serverws  tool=set_workspace_scope -> workspace scope reset to the server default
C4 turn 2  note=C:\tmp-p6val\serverws  tool=run_command     -> fallback after scoped dir deleted
```

## Deviations and notes

1. **Board-path pass-through fix landed with this validation.** The
   board-query check initially could not resolve the board because the
   chat tool dispatch did not pass the server's board path into the
   tool context when a chat had a scoped root. The fix (pass the board
   path explicitly at dispatch) is a product commit, separate from this
   document; the stub's explicit `board_path` argument also proves the
   scratch board resolves while the file scope points elsewhere.
2. **Harness turn-completion detection.** The first harness draft
   waited for two new message rows after the POST; because the user
   row may already be flushed when the POST returns, a content-only
   assistant reply (no tool calls) adds exactly one row and the wait
   timed out. Completion is now `count >= base + 1`, stability-gated
   (unchanged for >= 1.2s). Harness artifact, not a product defect.
3. **Stub tool-call repetition.** The engine re-sends the full
   conversation on every model call of a turn, so a keyword-match stub
   re-fired the same tool call after its result landed (the engine's
   duplicate-command loop guard blocked the repeats and aborted the
   turn). Each scripted branch now fires exactly once per
   (chat, branch); later calls in the branch return plain content.
   Harness artifact, not a product defect.
4. **Isolation.** The scratch server ran from the throwaway source
   copy with `PYTHONPATH` cleared and `__pycache__` purged, so imports
   resolved only within the copy. The live `src/ralphman/data/` directory
   was never read or written by the harness, and ports 8740/8741
   verified free after teardown.

## Conclusion

The Phase 6 scope-swap behavior works as designed end to end: an
unscoped chat keeps the pre-Phase-6 default (server workspace for
`run_command`, workspace-relative file tools), `set_workspace_scope`
takes effect on the next turn, an empty reset restores the default,
board/goal tools stay server-scoped while the chat's file scope points
elsewhere, a deleted scope directory degrades to the default with a
debug log record instead of crashing, and the scope persists on the
chat row across a server restart.