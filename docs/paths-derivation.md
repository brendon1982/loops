# Path Derivation Audit: What Each Constant Anchors To

Classification of every module-level path constant in `src/ralphman/paths.py`.
The rule (decision 10 in `docs/multi-workspace-plan/01-decisions.md`):

- **Data-derived** constants hang off `DATA_DIR`. They describe the
  workspace's *data location* — the artifacts that must survive a
  checkout move and be shared (or deliberately not shared) between
  server instances by data dir, not by source tree.
- **Workspace-derived** constants hang off `ROOT_DIR` (the source /
  workspace directory). They describe things that are inherently
  source-local.
- **App-relative** constants hang off `APP_DIR` (where the code
  lives). They locate the application's own files.

`configure()` recomputes every data-derived and workspace-derived
constant; reading them through `paths.<NAME>` (attribute access) keeps
consumers honest across reconfiguration.

## Classification table

| Constant | Anchors to | Rationale |
| --- | --- | --- |
| `RUNS_DIR` (`.ralph` export tree) | **data** | Run artifacts belong to the workspace's data location: two checkouts sharing a data dir export into the same tree, and relocating the checkout never orphans history. Moved off `ROOT_DIR` as part of decision 10. |
| `SERVER_LOG` | **data** | The server's rotating log file; per-instance suffix keeps instances distinct. |
| `CHAT_DB_FILE` (`chats*.db`) | **data** | Chat catalogue database. |
| `BOARD_DB_FILE` (`board.db`) | **data** | Board catalogue database. |
| Settings store path (`settings*.json`) | **data** | Rebuilt by `configure()` with the data-dir path. |
| Data-dir lock (`server.lock`, `server.pid`) | **data** | One-server-per-data-dir enforcement (`data_dir_lock.py`); it is the data dir's own invariant. |
| Goal databases (`goal_db_path`) | **data** | Derived from the card id under the current data dir (`board/_common`); the stored `cards.goal_db` column is only a resolve-at-read hint. |
| Control-plane `registry.db` | **data** | The registry store lives inside the data dir it supervises. |
| Launch logs (instance launcher) | **data** | Spawn logs for supervised server processes; they outlive no instance and belong with the data they describe. |
| Browser artifacts (`browser/artifacts.py`) | **data** | Screenshots/traces produced while serving; QA output belongs with the data dir. |
| `WORKTREE_ROOT_DIR` (`.worktrees`) | **workspace** | Worktrees are workspace-local by design: each server instance creates feature worktrees next to its own checkout. Moving it would let one checkout's worktrees collide with another's — deliberately NOT data-derived. |
| `APP_DIR`, `STATIC_DIR` | **app-relative** | They locate the application's own code and static assets; a moved tree relocates them together with the code. |

## Migration story for pre-existing `.ralph` trees

The move of `RUNS_DIR` was implemented **without** a read-side fallback
to `<workspace>/.ralph`:

- The old tree is left exactly where it is. The Logs view lists the new
  data-dir tree, which starts empty; the legacy tree is simply orphaned.
- Relocation is the move procedure's job (a sibling feature). The
  exporter is idempotent, so a hand-copy of the old `<root>/.ralph`
  into `<data_dir>/.ralph` before cutover preserves history; nothing in
  the read path (`goals_api.list_runs` / `read_run`) ever consults the
  legacy location.
- Rationale: a read-side fallback would keep two candidate roots alive
  forever (and keep asking "which one is real?" on every read). One
  explicit relocation step is simpler to reason about and to verify.

## Audit outcome

`RUNS_DIR` was the only data-derived constant that still hung off
`ROOT_DIR`; it was moved. Everything else classifies as already correct
above. Persisted *columns* (`cards.goal_db`, `features.worktree_path`,
`chats.scoped_root`) are out of scope for this audit — they are handled
by the resolve-at-read pattern documented in
`docs/multi-workspace-plan/01-decisions.md` and their sibling goals.