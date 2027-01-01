# Backend Boundary Contract

The contract an independent backend implementation (e.g. a C# server
decommissioning the Python one via strangler replacement) must honour:
the full HTTP + SSE endpoint surface, the data-dir file layout with its
SQLite conventions, and the durable event payload contract. Derived from
code inspection of the current package layout (`src/ralphman/...`); each
endpoint names the module that registers it so the doc stays traceable.

Conventions the whole surface shares:

- All JSON responses are `application/json; charset=utf-8`; errors are
  `{"error": "<message>"}` with a 4xx/5xx status (see
  `RalphManHandler._send_error_json`, `server_support/server_handler.py`).
- Request bodies are JSON; the handler caps a body at `2 × MAX_FILE_SIZE`
  (1 MiB × 2) by default — the chat messages route passes an explicit
  larger cap for base64 image attachments (`chat_api/routes.py`).
- Every 404 path drains any unread request body first (Windows resets
  the connection otherwise), and every request gets a per-request drain
  backstop — a second backend must tolerate clients that POST bodies to
  read-only endpoints.
- Vocabulary follows `docs/multi-workspace-plan/01-decisions.md`
  (workspace / workspace directory / data location). Project conventions
  (test discipline, static gates) live in `AGENTS.md` — not restated here.
- `/api/workspaces*` is deliberately **absent** from this server: those
  registry/supervision routes belong to the control plane
  (`control_plane.py`); a workspace server answers them with 404. The JS
  client (`static/js/api.js`) calls them only when a control-plane URL is
  configured.

## 1. HTTP endpoint surface

The router is `RalphManHandler` in `server_support/server_handler.py`:
every route delegates to a focused module. "Client call site" cites the
`static/js/api.js` method that exercises it (ground truth for the
consumer side).

### 1.1 Instance identity & settings

| Method + path | Registered in | Response |
| --- | --- | --- |
| GET `/api/status` | `status_api.py` (`instance_status`) | `{workspace_directory, data_directory, instance, host, port, control_plane}` — paths absolute, `instance`/`control_plane` null when unset |
| GET `/api/settings` | `server_handler.py` | `{settings, defaults}` — `defaults` is the built-in dict, additive (drives the modified-marker baselines) |
| POST `/api/settings` | `server_handler.py` → settings store | body `{...settings}` → `{"ok": true, "settings": saved}`; 400 on validation failure. Changes apply next loop start (the loop re-reads the file); saving while a loop runs is allowed |
| GET `/api/skills` | `server_handler.py` (`skills_payload`) | `{skills: [{name, description, origin, enabled_chat, enabled_loop, enabled_subagent}], maps: {chat, loop, subagent}}` — disabled skills stay listed |
| GET `/api/tool-icons` | `server_handler.py` (catalog from `tools/support/tool_icons.py`) | `{icons: {...}}` — per-tool icon map for tool bubbles |

### 1.2 Board (features & cards)

Registered in `board_api/routes.py`, `board_api/routes_cards.py`,
`board_api/routes_archive.py`; bodies in `board_api/cards.py`,
`board_api/features.py`, `board_api/tags.py`, `board_api/goal_db.py`.

Reads:

| Method + path | Response |
| --- | --- |
| GET `/api/board` | `{"columns": ...}` — cards grouped by column, each list ordered by position (`board_snapshot`) |
| GET `/api/board/history?limit=&offset=` | `{"history": [...]}` — paged board history (limit default 50, offset default 0; non-integers → 400) |
| GET `/api/board/features` | `{"features": [...]}` — live (non-archived) features, each with its `cards` payload |
| GET `/api/board/features/archived?limit=&offset=&title=` | paged archived listing (FTS title filter); **must be dispatched before** the generic `features/<id>` branch or "archived" parses as an id |
| GET `/api/board/features/<id>` | the feature record |
| GET `/api/board/features/<id>/history` | `{"history": [...]}` |
| GET `/api/board/cards/<id>` | card record plus `goal` (title/body read from the card's goal DB) and `progress` |
| GET `/api/board/cards/<id>/events?after_seq=&limit=` | new event rows for the card's goal DB (poller-fed); `after_seq` default 0, `limit` default 200, both must be ≥ 0 |
| GET `/api/board/cards/<id>/history` | `{"history": [...]}` |
| GET `/api/board/cards/<id>/iterations` | `{"iterations": [...]}` |
| GET `/api/board/cards/<id>/tags` | `{"tags": [...]}` |
| GET `/api/board/cards/<id>/links` | `{"links": [...]}` |
| GET `/api/board/cards/<id>/comments` | `{"comments": [...]}` |

Mutations (POST unless noted):

| Path | Body | Result / errors |
| --- | --- | --- |
| POST `/api/board/features` | `{title, description?, status?}` (strings) | 201 feature; 400 invalid status |
| PUT `/api/board/features/<id>` | `{title?, description?, status?}` | updated feature; 404 unknown |
| DELETE `/api/board/features/<id>` | — | `{"ok": true}`; 404 unknown; 500 on OS error |
| POST `/api/board/features/<id>/move` | `{status?, position?}` (position coerced to float) | updated feature; 409 "Cannot move…" |
| POST `/api/board/features/<id>/stop` | (body ignored) | `{"ok", "message"}` — 200/409 |
| POST `/api/board/features/<id>/archive` / `/unarchive` | (body ignored) | feature record; 409 when a goal loop is in flight. `/unarchive` suffix is checked before `/archive` |
| POST `/api/board/features/<id>/worktree/remove` | (body ignored) | `{"ok", "message"}`; 200/409. Explicit only — worktrees are never removed automatically (unmerged commits) |
| POST `/api/board/cards` | `{title, description?, goal?, feature_id?}` (strings) | 201 card (creates the card's goal DB + goal text row); 400/404 |
| PUT `/api/board/cards/<id>` | `{title?, description?, goal?}` | updated card; 409 on backlog-refusal |
| DELETE `/api/board/cards/<id>` | — | `{"ok": true}`; 409 while a goal is running (`goal_stop` refusal); 500 on OS error |
| POST `/api/board/cards/<id>/move` | `{column?, position?}` | updated card; 409 on wip-card refusal |
| POST `/api/board/cards/<id>/stop` | (body decoration only) | `{"ok": true}` 200; 404 unknown card; 409 other refusal |
| POST `/api/board/cards/<id>/force-progress` | (body decoration only) | same status convention as `/stop` |
| POST `/api/board/cards/<id>/tags` | `{add?: [str], remove?: [str]}` | updated tags; 400 bad list |
| POST `/api/board/cards/<id>/comments` | `{text?, author?}` (strings) | 201 comment |
| POST `/api/board/cards/<id>/comments/<comment_id>/send-to-loop` | `{send: bool}` | updated comment; 404 unknown comment |

### 1.3 Chats

Registered in `chat_api/routes.py` (siblings: `chat_api/status.py`,
`chat_api/subagents.py`, `chat_api/branch.py`, `chat_api/archive.py`,
`chat_api/explain_command.py`, `chat_api/image_file.py`).

Reads:

| Method + path | Response |
| --- | --- |
| GET `/api/chats` | `{"chats": [...]}` |
| GET `/api/chats/<id>` | the chat record (messages included) |
| GET `/api/chats/archived?limit=&offset=&title=` | `{chats, limit, offset}` — dispatched before the generic `<id>` branch |
| GET `/api/chats/do-later?limit=&offset=&title=` | same shape; same pre-emption reason |
| GET `/api/chats/ask-agent/options` | the declarative option maps (`ask_agent_templates.OPTION_MAPS`) — single source of truth for the ask-agent menu |
| GET `/api/chats/<id>/queued` | `{"queued": [...]}` |
| GET `/api/chats/<id>/subagent-runs` | `{"runs": [...]}` |
| GET `/api/chats/<id>/subagent-runs/<run_id>/events?after_seq=&limit=` | paged run events (limit default from `subagents.EVENTS_PAGE_LIMIT`) |
| GET `/api/chats/<id>/image?path=` and GET `/api/chat-image?path=` | guarded image bytes (`image_file.py`): path-scoped to the chat's workspace scope / the server workspace root; unknown chat 404s first; missing `path` 400s |

Mutations (POST unless noted):

| Path | Body | Result / errors |
| --- | --- | --- |
| POST `/api/chats` | `{title}` | 201 chat |
| POST `/api/chats/<id>/messages` | `{text, attachments?: [{name, mime, data}]}` | **202** accepted; attachments must be `image/*` base64 within `chatImageMaxSizeMB` (default 10); 429 queue full, 409 turn busy, 400 bad/oversized attachment (body cap = image limit × 4/3 + 1 MiB slack) |
| POST `/api/chats/<id>/stop` | (body ignored) | `{"ok": true, "stopping": true}` or 409 "not in a stoppable state" |
| POST `/api/chats/<id>/cancel-watch` | (body ignored) | chat record; 409 no watch pending |
| POST `/api/chats/<id>/position` | `{position}` | chat record (reorder) |
| POST `/api/chats/<id>/archive` / `/unarchive` / `/do-later` / `/undolater` | (body ignored) | chat record |
| POST `/api/chats/<id>/branch` | `{atSeq: int ≥ 1}` | 201 new chat; 400 invalid cut |
| POST `/api/chats/ask-agent` | `{card_id, card_kind, option, question_text?}` (`card_kind` must be an `OPTION_MAPS` key) | **202**; 404 unknown card/feature |
| POST `/api/chats/<id>/explain-command` | `{tool_call_id}` | one-shot model explanation; 400 unknown/non-`run_command` tool call, 502 provider failure (synchronous call on the request thread) |
| POST `/api/explain-command` | `{command, result?}` | generic sibling for loop-log surfaces; 502 provider failure |
| DELETE `/api/chats/<id>` | — | `{"ok": true}`; 409 turn busy; 500 OS error |
| DELETE `/api/chats/<id>/queued/<message_id>` | — | `{"ok": true}`; publishes `queue_removed` on the chat channel; 404 unknown id |

### 1.4 Loop runs (`.ralph` export tree)

`goals_api.py`. Read-only views of the log-exporter's mirrored run
folders under `<data dir>/.ralph` (see §2).

| Method + path | Response |
| --- | --- |
| GET `/api/runs` | `{"runs": [{id, iterations: [int], modified}]}` newest first |
| GET `/api/runs/<id>` | `{id, config, iterations, iteration_tokens: {n: int|null}}` — tokens are completion-only sums from the exported JSONL usage; null hides the figure |
| GET `/api/runs/<id>/iterations/<n>` | `{id, iteration, events: [...canonical_jsonl_event...], system_prompt}` — parses `iter-NN.jsonl` + `iter-NN.system.txt`; unparseable lines become `{"event": "parse_error", ...}` |

Run ids match `^[A-Za-z0-9][A-Za-z0-9._\-]*$` (path-traversal safe);
iterations match `iter-(\d+)\.(jsonl|system\.txt)`.

### 1.5 Scheduler / coordinator / system lifecycle

`server_handler.py` → `scheduler_service` (`lifecycle.py`, `status.py`).

| Method + path | Response |
| --- | --- |
| GET `/api/scheduler/status` | `{running, currentCardId, blockedCards, halted, coordinator, watchdog}` |
| POST `/api/scheduler/start`, `/api/coordinator/start`, `/api/system/start` | `{"ok", "message"}` — 200 or 409 |
| DELETE `/api/scheduler/stop`, `/api/coordinator/stop`, `/api/system/stop` | same convention |

`system_start`/`system_stop` span scheduler + coordinator together.

### 1.6 Health, prompts, durable events

| Method + path | Registered in | Response |
| --- | --- | --- |
| GET `/api/health` | `health_api.py` | the aggregator's in-memory snapshot: `{status, generated_at, subsystems: {<name>: {status, published_at, stale_threshold, stale, effective_status, data}}}`; empty snapshot (not an error) when no publisher has run |
| GET `/api/prompts` | `prompts_api.py` | catalog: one entry per kind (`chat`, `loop`, `subagent`, `classifier`) with section structure + previews |
| GET `/api/prompts/<kind>?variant=current\|default` | `prompts_api.py` → `prompts_render.py` | full render through the REAL builders; 400 bad variant, 500 render failure; read-only |
| GET `/api/events/queue?limit=&after_seq=&channel=` | `events/api.py` | `{"rows": [...], "cursors": {...}}` — limit default 500, hard cap 2000; degrades to empty views (with a log record) on an unmigrated DB |
| GET `/api/events/dead-letter?limit=` | `events/api.py` | `{"rows": [...], "available": bool, "note"?}` — graceful degrade when the `dead_letter` table is absent |

### 1.7 Static files & index

`server_handler.py` + `server_support/index_render.py`,
`server_support/static_files.py`. `GET /` and `/index.html` serve the
assembled index (skeleton + `partials/`); everything else is served from
`static/` with path-traversal guards (`..`/absolute → 404). HTML and
static assets are served `Cache-Control: no-cache` — a replacement
backend must not introduce stale caching of client assets.

## 2. SSE surface

`GET /api/events` (`sse.py::serve_sse`) — exactly one of `?chatId=<id>`
or `?channel=<name>` (both or neither → 400; unknown chat → 404).

- Frames: `event: <type>\ndata: <json>\n\n` until the client disconnects,
  the module-level `sse_shutdown` flag is set (set by
  `processes.shutdown_all()` so held-open handlers exit promptly), or the
  subscriber queue drops.
- Heartbeat: a `: ping` comment every `SSE_HEARTBEAT_SECONDS` (15 s)
  keeps idle connections alive and surfaces dead ones.
- Channels (validated by `sse.validate_sse_channel`):

| Channel | Event types carried | Notes |
| --- | --- | --- |
| `<chat-id>` (via `?chatId=`) | `chat_updated`, `turn_error`, queue events (`queue_removed`, etc.) | In-memory only — chat events never enter the durable log. No board bleed |
| `board` | card/feature lifecycle (`card_created`…`feature_stop_requested`), `scheduler_status`, `coordinator_status`, `card_tags_updated`, `card_comment_added` | Durable (board topic) + bus |
| `card-<id>` | the card's goal-DB event rows | Overlay fed by the server-side card poller (`board_api/cards.py::_ensure_card_poller`), **plus** the `board` base layer merged in: each board frame is wrapped `{"channel": "board", "type": ..., "data": ...}`. Card must exist → 404 otherwise |
| `feature-<id>` | the feature's transition events | Same board base-layer merge. Feature must exist → 404 |
| `chats` | `chat_reordered` and other chat-list-level events | Plain single-channel subscription |
| `health` | `health_updated` | Lightweight notify (`health/bridge.py`): verdict + per-subsystem status map only — the client refetches `GET /api/health` |
| `events` | `queue_event`, `dead_letter_event` | Notify only: `{"list": "queue", "seq": n}` — never the row; the client refetches `/api/events/queue` (server-authoritative refetch-on-event template, `docs/live-updates.md`) |
| `runs` | `runs_updated` | Published by the log exporter after a flush appends to `.ralph`; client refetches `/api/runs` |

Client side: `static/js/events.js` owns one `EventSource` per logical
subscription (`/api/events?chatId=` or `?channel=`), dispatching by
event name to a handler registry.

## 3. Data-dir layout

Everything writable lives under one data directory:
`src/ralphman/data/` by default, relocated by `--data-dir`, with an
instance suffix (`--instance <name>`) on selected files
(`paths.py::configure`, `settings/defaults.py::instance_suffix`). The
workspace directory (source checkout, `paths.ROOT_DIR`) is strictly
distinct; `.worktrees/` next to it holds per-feature git worktrees.

```
<data dir>/
  board.db                     # board catalogue + durable event queue (WAL)
  chats.db                     # chat catalogue (WAL)
  chats/
    chat-<id>.db               # per-chat message databases (WAL)
  settings.json                # loop settings (settings<suffix>.json per instance)
  server.lock                  # OS advisory single-writer lock (contents unused)
  server.pid                   # owner PID + start-time stamp (metadata only)
  server.log                   # structured server log (server<suffix>.log)
  goals/
    goal-<card_id>.db          # one DB per card: goal text, iterations,
                               #   events, progress (NO instance suffix —
                               #   card ids are globally unique)
  .ralph/
    <run-id>/
      config.json
      iter-NN.jsonl            # exported loop events (log exporter mirror)
      iter-NN.system.txt       # the iteration's system prompt
```

Ownership rules:

- **One writer per data dir, enforced** (`data_dir_lock.py`): an OS
  advisory lock (`LockFileEx` / `fcntl.flock`) over `server.lock` at
  startup; `server.pid` carries the human-readable stamp (kept outside
  the locked file because Windows byte-range locks deny reads too). A
  contended start against a live holder refuses; only a verifiably dead
  holder is taken over. See `docs/data-dir-ownership.md` for the
  serving-pages rule and orphan-cleanup discipline.
- **`board.db`** owns the board schema (cards, features, history,
  search, tags, links, comments — board migrations) **and** the durable
  event queue tables `events_log`, `event_cursors`, `dead_letter`
  (board migrations 12 and 14). `events_log` row: autoincrement `seq`
  (global ordering), `channel` (topic), `type` (message parity; NULL on
  pre-migration-14 rows, readers fall back to `payload["type"]`),
  `payload` (JSON text), `created` (REAL, pruned by age + count).
- **`chats.db`** holds the catalogue; each chat's messages live in a
  per-chat database under `chats/` next to it, with the catalogue and
  per-chat DBs on **separate schema lists**
  (`migrations/chat_migrations.py` — `"chats"` vs `"chat-messages"`).
- **Goal DBs** (`goals/goal-<card_id>.db`, `"goal"` schema in
  `migrations/goal_migrations.py`) are resolved by
  `board.resolve_goal_db`: the stored `cards.goal_db` column is a hint,
  the canonical `goals/goal-<card_id>.db` path wins when the hint is
  stale (data dir moved).
- **Instance-suffix contract**: board, chat, settings, and server-log
  files carry the suffix; goal DBs deliberately do not.

### SQLite connection conventions

A second backend MUST reuse these conventions, not its own defaults:

- **Never bypass the store connection machinery.** Every read/write goes
  through the store's connect path (`migrations/helpers.py::connect`,
  `sqlite_conn.connect`, `ChatStore._connect_chat`, …). A raw
  `sqlite3.connect` — especially a "cheap" `mode=ro` fast path — skips
  lazy migrations and crashes with `no such table` against databases
  predating a schema change. The `no-raw-sqlite-connect` semgrep rule
  exists for this reason; a fast path that skips the DB entirely (file
  does not exist) is fine, one that skips migrations is not.
- **Pragmas**: connections run `PRAGMA journal_mode=WAL` (best-effort —
  it needs an exclusive lock; a failure is logged and skipped) +
  `PRAGMA synchronous=NORMAL` (`migrations/helpers.py`). Tests use the
  `journal_mode="OFF"` seam via `paths.configure`; production never sets
  it.
- **Migrations are append-only**: schema version lives in
  `PRAGMA user_version`; never edit a shipped migration, add the next
  version. Check which database (board vs per-chat vs goal) a table
  belongs to before registering, and every schema change needs a
  step-up test against a database at the previous version.

## 4. Durable event contract

`events_log/contract.py` is the single source of truth for the durable
queue's payload shape: producers build payloads through the `make_*`
constructors, consumers decode through `decode_event`, which validates
the row and raises `ContractError` on a mismatch (logged with the row's
identifying ids first — a shape violation is loud, not silent; under
the ack contract a raising handler is a `failed` outcome: retry, then
dead-letter). AGENTS.md mandates this mechanically
(`durable-publish-typed-payload` semgrep rule) — a second backend
should reproduce the same validation rather than trusting producers.

Every payload carries a `type` stamp plus the identifying record(s):

| Constructor (channel/topic) | Payload |
| --- | --- |
| `make_card_moved` / `make_card_event` (`board`) | `{type: card_created\|card_updated\|card_moved, card: <full record>}` |
| `make_card_id_event` (`board`) | `{type: card_deleted\|card_stop_requested\|card_force_progress_requested, cardId}` |
| `make_feature_event` (`board`) | `{type: feature_created\|feature_updated\|feature_moved, feature: <full record>}` |
| `make_feature_id_event` (`board`) | `{type: feature_deleted\|feature_stop_requested\|feature_archived\|feature_unarchived, featureId}` |
| `make_goal_transition` (`goal.transition`) | `{type, cardId}` |
| `make_goal_iteration` (`goal.iteration`) | `{type, cardId, iteration: int, status: str, steps?: int\|null}` |
| `make_feature_transition` (`feature.transition`) | `{type, featureId}` |
| `make_chat_classify` (`chat.classify`) | `{type, chatId}` |
| `make_subagent_job` (`subagent.job`) | `{type, runId}` |
| `make_board_mirror` (`board` mirror convention) | `{type: <inner type>, data: <any>}` — the one passthrough the static taxonomy does not enumerate |

Board status/annotation events (`scheduler_status`,
`coordinator_status`, `card_tags_updated`, `card_comment_added`,
`card_comment_updated`) are contract-exempt beyond the type stamp —
their extra fields are the producer's business.

Consumers and their topics:

- **Watch dispatcher** — `board`, `goal.transition`,
  `feature.transition`, `goal.iteration` (fires
  `iteration_completed` subscriptions; published by the loop runner on
  every iteration finish, terminal or not).
- **Chat consumer** — `chat.classify` (turn-worker handoff; malformed
  row is `ignored`, never its work).
- **Subagent worker** — `subagent.job` (dedicated queue; a long brief
  never blocks board or chat consumers).

Delivery semantics (`events_log/store.py`,
`events_log/constants.py`):

- Per-consumer cursors (`event_cursors`, high-water mark, never moves
  backwards); at-least-once delivery — a consumer that crashes before
  acking re-reads. Failures past the retry bound park the row in
  `dead_letter` (keyed `(consumer, seq)`) so the cursor advances.
- Retention: prune rows older than `RETENTION_DAYS` (7) and beyond the
  newest `MAX_ROWS` (100 000); a lagging cursor is clamped forward to
  the oldest surviving seq (the log is a signal channel, not an
  archive).
- `publish(channel, type, payload)` commits the durable row **first**,
  then fans out on the in-memory bus and posts a `queue_event` notify
  on the `events` SSE channel. Board-channel rows are excluded from the
  notify (they already ride `board`).
- **Out of scope: the in-memory SSE bus** (`events/bus.py`). Chat
  channels (`<chat-id>`) and the `card-<id>` goal-event feed are
  high-volume UI transports only — they never enter the durable log.
  A replacement backend does not need durability for them, only for
  the topics above.

## 5. Strangler slice order

Recommended order for replacing this backend slice by slice, with
rationale (statelessness, test coverage, thread-sensitivity):

1. **Stateless read APIs first** — `/api/status`, `/api/settings`
   (GET), `/api/skills`, `/api/tool-icons`, `/api/health`,
   `/api/prompts*`, `/api/runs*`, `/api/events/queue|dead-letter`.
   Pure serialisation of in-memory state, settings files, or the
   `.ralph` export tree; no threads, no writes, trivially
   contract-testable against the JS client's `api.js` call sites. The
   runs/events endpoints are especially cheap: they read files and the
   queue tables without touching live subsystems.
2. **Board reads, then board mutations** — `board_api` GETs are store
   reads (snapshot, histories, paged listings). Mutations come next
   because they fan out durable events + bus publishes and must respect
   the store's migration machinery. High test coverage in
   `ralphman/tests` (chat/board endpoint suites) pins the status-code
   conventions (404/409/400 mapping above).
3. **Chat reads + chat mutations** — the chat surface is the most
   thread-sensitive: turn worker, queue depth caps (429), turn-busy
   (409), watch cancellation, attachment validation. Migrate its reads
   before the writes; the durable `chat.classify` handoff moves with
   the chat consumer, not before it.
4. **SSE last-ish, but before the loop engine** — `/api/events` is
   protocol-simple (ping + `event:`/`data:` frames) but multiplexes the
   board base layer and the card poller; do it once the producers
   (board, chat, health bridge, log exporter) are behind the boundary.
5. **Loop engine (scheduler/coordinator/system lifecycle) dead last** —
   `/api/scheduler/*`, `/api/coordinator/*`, `/api/system/*` control
   long-lived threads (loop runner, feature coordinator, consumer
   watchdog, card poller, log exporter) that share the data dir with
   every other slice; the data-dir lock and recovery sweep assume one
   owner process. Replacing them means replacing the process model, so
   it is the final slice, done only when every API surface it touches
   already has a replacement.

Each slice keeps the data dir single-writer: a replaced slice must go
through the same store connection machinery and event contract until
the Python process is gone, so mixed-old/new operation is safe by
construction.