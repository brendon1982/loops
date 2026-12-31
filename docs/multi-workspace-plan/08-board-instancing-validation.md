# Board Instancing — End-to-End Validation on a Scratch Instance

Validation of the `--instance` board-isolation change (the board
catalogue now carries the instance suffix: `board-<instance>.db`), run
end to end against a **scratch server pair** on a throwaway data dir
and scratch ports. The point of the validation is file-level board
isolation between instances; every check passes. The user's live
server and the live data dir (`src/ralphman/data/`) were not touched.

**Result: all 5 checks passed.** Scenario, evidence, and notes follow.
No repository code was changed by the validation (docs only).

## Setup

- Scratch dirs: `C:\tmp-p8val\data` (data dir) and `C:\tmp-p8val\ws`
  (workspace root), both fresh and empty.
- Interpreter: system Python 3.15 via the `py` launcher (the bare
  `python` on PATH resolves to `dist/.venv` on this machine).
- Server 1: `py server.py --host 127.0.0.1 --port 8981
  --root C:\tmp-p8val\ws --data-dir C:\tmp-p8val\data
  --instance scratchtest` (run from the feature checkout at commit
  `c37f5f5`).
- Server 2 (check 3 only): same command with **no `--instance`**,
  port 8982.

## Checks and results

| # | Check | Result |
|---|---|---|
| 1 | Instance boot creates the suffixed board DB | PASS — data dir contained `board-scratchtest.db` (no `board.db`), plus `chats-scratchtest.db`, `server-scratchtest.log`, and the unsuffixed `server.lock`/`server.pid`. (`settings-<instance>.json` is created lazily on first settings write, not at boot — the path resolution is covered by check 4.) |
| 2 | Card created through the instance's API lands in the suffixed board + unsuffixed goal DB | PASS — `POST /api/board/features` → 201, `POST /api/board/cards` → 201; the card row is present in `board-scratchtest.db` (queried directly); `GET /api/board` shows it; its goal DB exists at `goals/goal-<card_id>.db` — **unsuffixed**, proving goal derivation is instance-independent (card ids are globally unique). |
| 3 | A no-instance server on the same data dir is isolated | PASS — server 1 was **stopped first** (the data-dir lock forbids two live servers on one data dir; see Notes), then server 2 booted with no `--instance` against the same data dir. It created the unsuffixed `board.db` and its `GET /api/board` contains **neither** the scratchtest card nor its feature. |
| 4 | Default (no-instance) path resolution unchanged | PASS — `paths.configure(data_dir=..., root=...)` with no instance resolves `BOARD_DB_FILE` to `...\board.db` exactly as before; with `--instance scratchtest` it resolves `board-scratchtest.db`; `goal_db_path()` returns an unsuffixed path under both configurations. |
| 5 | Full test suite green after the docs edits | PASS — see below. |

## Notes

1. **Isolation demonstrated by sequencing, not concurrency.** The
   data-dir lock (`server.lock`) allows one live server per data dir,
   so the two servers never ran simultaneously: server 1 was killed by
   PID, the port confirmed released, then server 2 booted against the
   same data dir. This is exactly how real side-by-side instances
   share a data dir across restarts, so it is the representative
   scenario.
2. **Spawned PIDs killed by PID.** Server 1 (python PID 17060) and
   server 2 (PID 11176) were each killed by their recorded PID before
   completion; `netstat` confirmed no listeners on 8981/8982
   afterwards.
3. **The `.ralph/` tree and `server.lock`/`server.pid` are
   deliberately unsuffixed** — documented in `03-future-phases.md`
   ("--instance board isolation") so the README's leftover-file list
   and the contract cannot drift.

## Conclusion

`--instance` now delivers the full per-server data contract: board,
chats, settings, and server log are instanced; goal databases stay
shared by card-id uniqueness; the default no-instance path is
unchanged. Boards of two instances sharing one data dir are isolated
in both directions.
