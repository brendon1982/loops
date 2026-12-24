# Investigation: Branching a conversation off of any message

**Date:** this iteration
**Goal:** Investigate what it would take to add "branch this chat from message X" —
creating a whole new chat (with its own database) whose transcript is a
prefix of the source chat, with everything chat-scoped (subagent runs,
links, stop flags, queue, compactions) either copied, sanitized, or
deliberately dropped. Investigate only; no implementation.

## 1. What exists today — the storage model

Two SQLite databases per server instance (all in the data dir):

- **Catalogue** `data/chats.db` (`ralphman/migrations/chat_migrations.py`,
  `CHATS_SCHEMA`): the `chats` table (id, title, created, updated,
  position, classified, scoped_root, status ∈ live/do_later/archived)
  plus the chat-scoped side tables that must resolve *before* a per-chat
  DB exists: `chat_stop_flags`, `chat_card_links`, `subagent_runs`.
- **Per-chat DB** `data/chats/chat-<id>.db` (`CHAT_MESSAGES_SCHEMA`),
  created lazily on first connect by `ChatStore._connect_chat`
  (`ralphman/chats/messages.py`): `messages` (seq AUTOINCREMENT PK, role,
  content, tool_calls JSON, tool_call_id, usage, attachments,
  subagent_run_id, created), `compactions` (tool_call_ids JSON, summary,
  subagent_run_id), `queued_messages` (text, attachments).

Key invariant for branching: **`seq` is a per-chat AUTOINCREMENT** and is
the universal ordering + identity key — API-view compaction modes
(`truncate_cutoff_seq`, `newest_attachment_seq`), the UI bubble
identity (`data-message-seq`), the subagent projection (`model_seqs`),
and every windowing path all key on it.

### Subagents specifically

- **Run records persist** in the CATALOGUE (`subagent_runs` table):
  id, chat_id, brief, label, status, iterations, token tallies, report
  (JSON), error, interruptions counter, started/finished, and
  **`tool_call_id`** — the parent transcript's dangling `subagent` call
  id that parked the turn and started the run. This column is exactly
  the "link back to the tool call" the question asks about: it already
  exists (catalogue migration 13).
- **Transcripts persist** in the PARENT chat's per-chat DB, reusing the
  `messages` and `compactions` tables, scoped by the nullable
  `subagent_run_id` column (`ralphman/chats/subagent_runs.py`). They
  share the chat's seq sequence. Chat messages carry `NULL`.
- The run lifecycle is storage-only in the store; the runner
  (`ralphman/subagent/worker.py`, `recovery.py`) owns transitions.
  Restart recovery scans `list_running_subagent_runs()` (catalogue-only)
  and resumes any `running` run from its persisted transcript.
- Delivery (`ralphman/subagent/parking.py`): when the last run of a
  parked batch settles, one digest tool result is appended per dangling
  `subagent` call (matched via `subagent_runs.tool_call_id`), then the
  chat resumes once.
- **Watch parking** uses the same seam: `PARKABLE_TOOL_NAMES =
  ("goal_watch", "feature_watch", "subagent")` (`chat_engine/park.py`).
  A dangling parkable call *is* the parking signal; the dispatcher
  answers it later.
- A turn-start repair net (`chat_engine/repair.py`) answers every
  dangling NON-parkable call with a cancellation placeholder so the
  transcript never ships a malformed tool-call group. Parkable dangling
  calls are deliberately left dangling.

### Other chat-scoped state

| State | Where | Lifecycle notes |
|---|---|---|
| messages | per-chat DB | seq-ordered transcript |
| compactions | per-chat DB | reference tool-call RESULT ids; drive the API view's strip/placeholder/truncate modes |
| queued_messages | per-chat DB | held while a turn runs / while parked |
| chat_card_links | catalogue | many-to-many chat↔card ("ask agent" reuse); orphan rule: dies with the chat |
| chat_stop_flags | catalogue | durable stop request; cleared only by user action |
| subagent_runs | catalogue | status running→terminal; report/error/tallies |
| subagent transcripts | parent per-chat DB (subagent_run_id) | the run's state for recovery |
| scoped_root | catalogue column | the chat's workspace scope; NULL = server default |
| classified | catalogue column | once-per-chat auto-classifier guard |
| position / status / title | catalogue column | list ordering; live/do_later/archived |

Turn machinery is **in-memory only** (turn manager, SSE bus, event
streams keyed by chat id) — nothing durable to sanitize there, but a
branching API must decide what to do if the source chat has a live turn.

### Front end

`buildMessageNode` (`static/js/chat-messages.js`) already stamps
`div.dataset.messageSeq = message.seq` on EVERY bubble wrapper and
`dataset.toolCallId` on tool results — the DOM hook a per-message
"branch from here" affordance needs already exists, no render surgery
required (just an action button + hover styling). The route table is
suffix-matched in `chat_api_routes.handle_chats_post`
(`/api/chats/<id>/archive` etc.), so a new `/api/chats/<id>/branch`
route drops in cleanly.

## 2. The branch operation — core mechanics

Semantics: new chat = new catalogue row + new per-chat DB whose
transcript is the source chat's messages with `seq <= S` (the branched
message, inclusive), with every subagent-scoped row dropped and every
other chat-scoped side table handled deliberately.

### 2.1 The seq remap trap (the one sharp edge)

Copying rows verbatim would carry the source's seq values into the new
DB — but AUTOINCREMENT means the *next* `add_message` in the new chat
would continue from `MAX(seq)` of the copied rows, which is fine ONLY if
the copy preserves seq values. Two viable approaches:

1. **Copy verbatim, keep seqs.** Insert the copied rows with their
   original seq values (`INSERT INTO messages (seq, ...) VALUES
   (seq, ...)` — sqlite permits explicit PK inserts). SQLite bumps
   `sqlite_sequence` to MAX(seq) automatically, so subsequent inserts
   continue cleanly. Everything downstream (compaction flags, API view,
   UI marking) works with zero re-keying, and seq values keep a stable
   meaning across the fork. Downside: the branched chat's seqs are not
   self-evidently "its own"; harmless.
2. **Remap seqs 1..N.** Requires rewriting `compactions.tool_call_ids`?
   No — compactions reference tool-call ids (strings), not seqs. But
   the truncate-mode cutoff and attachment rules are computed at read
   time from the rows, so a remap is also safe. More work, no benefit.

**Recommendation: copy verbatim.** It is one extra column in the INSERT
and avoids every re-keying question.

### 2.2 What to copy from the per-chat DB

- `messages` with `subagent_run_id IS NULL` and `seq <= S`: copy
  verbatim (approach 2.1).
- `compactions` with `subagent_run_id IS NULL`: see 3.3.
- `queued_messages`: do NOT copy (3.4).

### 2.3 Validity constraints on the cut point S

The copied prefix must be a well-formed transcript for the branched
chat's future turns, because the engine's hard constraints apply to the
API view (OpenAI-compatible endpoints reject orphan `tool_calls` or
orphan `tool` results):

- **No dangling parkable call at or before S** is the clean case: if
  message S is an assistant message announcing a `subagent`/watch call
  whose result comes after S, the prefix ends mid-batch — the call is
  left dangling forever in the new chat (the repair net deliberately
  ignores parkable calls). This is the single most interesting
  sanitization case and it dovetails with the subagent linking.
- **Mid-batch cut** (S lands inside a tool group: some results
  answered, the group's assistant message answered): the prefix is
  still well-formed as long as every kept assistant `tool_calls` entry
  has a kept `tool` result. Cutting *between* the assistant message
  and its first result, or after some results, is malformed.
- **Attachments**: carried on rows, copied with them; the read-time
  strip rule (newest attachment keeps images) recomputes naturally.

Practical rule: the branch endpoint should cut at a seq that is either
(a) a `user` message (always safe — groups start with the assistant
message that follows), or (b) the seq of the tool result that *completes*
a batch (safe), or (c) an assistant message with NO tool_calls (safe).
Anything else (assistant message with tool_calls whose results are
after the cut; a tool result whose group-mates straddle the cut) should
be rejected with a clear 400, or auto-snapped to the nearest safe
boundary. The UI already knows each bubble's seq and role, so it can
only offer the action at safe messages.

### 2.4 The park-detection tie-in (answers the subagent question)

> **RESOLVED (post-discussion):** the reject-only-at-unsafe-cuts policy
> below is settled — validation is per-cut-point, never chat-level, and
> the dangling window is the ONLY invalidity. See §5 for the full
> decision log.

"Strip out the subagent stuff that comes after the branched message"
reduces to a prefix computation over the transcript, and
`park.dangling_calls` already implements the needed primitive:

1. Load the source prefix (messages with `seq <= S`, chat rows only).
2. Compute `dangling_parkable_calls(prefix)` — any parkable call
   announced at or before S without a result ≤ S.
3. **If none**: clean branch; copy the prefix as-is.
4. **If any**: two sub-cases:
   - The dangling call is a `subagent` whose run is still
     `running` (or was never settled): the parent is genuinely parked.
     Options: (a) refuse the branch while parked (simplest, defensible —
     "wait for the batch to settle"), (b) cut the assistant message
     carrying the dangling call entirely (the user loses the call's
     visible trace but the prefix is valid), or (c) append the same
     interruption-placeholder text the cancel path uses
     (`repair.ORPHAN_CALL_RESULT` family) as a synthesized tool result,
     so the new chat is immediately well-formed and the model is told
     the call was cancelled. (c) reuses an existing, model-tested
     pattern and is the most user-friendly.
   - The dangling call is a watch call: same decision space; the watch
     itself (subscription) is a separate live mechanism — see 3.5.

### 2.5 Subagent runs: copy, link, or drop?

Three candidate policies; they compose (they act at different layers):

- **Run records (catalogue rows):** a branched chat should NOT own the
  source's run records — `list_subagent_runs` drives the subagents
  banner and the restart-recovery scan, and a copied `running` row
  would make the NEW chat's recovery try to resume a run whose
  transcript lives in the SOURCE chat's DB (the transcripts were not
  copied). Cleanest: **do not copy run rows; do not copy run
  transcripts** (they are `subagent_run_id`-scoped rows in the source
  DB and are filtered out of the prefix copy anyway).
- **The link back (`subagent_runs.tool_call_id`):** already exists and
  is the right primitive for *sanitization* (deciding which runs were
  started at-or-after the cut point — runs with
  `started > created_of(S)`, equivalently whose `tool_call_id` dangles
  at or after S in the prefix). But linking the BRANCHED chat to the
  source's runs is a different feature (shared run identity across two
  chats) — it would break the orphan rules and the recovery scan's
  chat-scoping. **Recommendation: no cross-chat run linkage in v1.**
  Use `tool_call_id` only as the sanitization signal if policy (b)/(c)
  of 2.4 needs to name the affected runs in the UI.
- **The digest tool results in the transcript:** a settled subagent
  call leaves its digest as a `tool`-role chat message (not run-scoped)
  — it IS part of the prefix and copies like any other message. That is
  correct: the branched chat inherits the knowledge that the batch ran.
  Only the *live/dangling* case needs the 2.4 treatment.

### 2.6 Catalogue row for the new chat

`create_chat()` + deliberate overrides:

- title: e.g. `"<source title> (branch)"` — or leave to the
  auto-classifier; note `classified` should start 0 on the new row so
  the classifier can rename it once (the guard column exists for
  exactly this; `create_chat` already leaves it 0).
- position: append at end (existing convention) or midpoint-insert
  next to the source chat if the UI wants branches adjacent (the
  catalogue stores REAL positions precisely for this).
- scoped_root: **copy from the source chat** — a branch of a
  conversation is about that conversation's workspace.
- status: `live`.

## 3. Full sanitization inventory (every chat-scoped thing)

| Item | Action on branch | Rationale |
|---|---|---|
| messages (seq ≤ S, run_id NULL) | **copy verbatim, keep seqs** | the transcript prefix; 2.1 |
| messages (subagent_run_id NOT NULL) | **never copied** (filter) | run transcripts belong to the source chat's DB |
| compactions (chat's own) | **drop all**, or drop only those referencing ids at/after S | a compaction's stripped ids are result ids; if all referenced results are in the prefix, the flag could be kept — but all-or-nothing stripping means a kept compaction would re-apply to the prefix's view; simplest correct v1: **drop all chat compactions** so the branched chat starts uncompacted (the prefix is short by definition — it ends at S). Run-scoped compactions are never copied anyway |
| queued_messages | **do not copy** | queued text belongs to the source chat's live dispatch |
| chat_card_links | **do not copy** (v1) | "ask agent" reuse semantics: the card's chat is the source; a branch is a side conversation. (An `inherit_links` opt-in flag is a trivial later add — the table is many-to-many already) |
| chat_stop_flags | **do not copy** | a stop request was about the source chat's parked/queued state |
| subagent_runs (records) | **do not copy** | recovery/banner semantics are chat-scoped; see 2.5 |
| subagent transcripts | **not copied** (run-scoped rows filtered) | — |
| classified flag | **leave 0** on the new row | lets the classifier title the branch once |
| scoped_root | **copy** | same workspace as the source |
| status/position/title | new row: live, end-of-list (or adjacent), "(branch)" suffix | — |
| in-memory turn / SSE stream | branch endpoint should reject (409) while the source chat has a running turn, or branch only the persisted prefix and let the running turn continue in the source | the turn manager is in-memory; nothing durable to sanitize |
| event log (`events_log`) | durable rows reference chat ids; a branch creates a new id — old rows keep pointing at the source chat, which is correct. No migration needed; a "branched from" breadcrumb would be a new durable event type | — |
| board linkage | none direct (chats reference cards, not vice versa) | — |

## 4. Where the code would live

- **Store:** a `branch_chat(source_id, at_seq)` method. The per-area
  mixin pattern fits: a new `ralphman/chats/branch.py`
  (`BranchOperations`) mixed into `ChatStore` — it needs `_connect_chat`
  (both source and target), `_catalogue`, and `_flush_now`, all already
  available on the store. The copy is one transaction per DB; no
  cross-DB atomicity exists in this schema style (same posture as
  `delete_chat`: catalogue first, file ops after) — for a *create*
  path the failure order is benign (a half-created branch chat can be
  retried/deleted; nothing existing is mutated).
- **API:** `POST /api/chats/<id>/branch` with `{atSeq}` in
  `handle_chats_post` (suffix-match pattern), delegating to a
  `chat_api.branch_chat` helper that does: validity check (2.3), park
  handling (2.4), store call, `chat_created` catalogue event publish
  (reuse `_publish_catalogue_event`), then navigate-the-UI semantics
  (the client opens the new chat on the 201).
- **Cut validation** belongs in the store or a pure helper next to
  `park.py` (it needs `dangling_calls` + the role/tool_calls shape —
  the primitives are all there).
- **UI:** a hover action on message bubbles in `buildMessageNode`
  (the `data-message-seq` hook exists), enabled only at safe cut
  points (2.3); confirm dialog via `confirm.js`; on success the client
  refetches the chat list (`chat_created` event already inserts the row
  in place) and opens the new chat.
- **Tests:** a `ralphman/tests/test_chats_branch.py` area module —
  sandboxed data dir per AGENTS.md, covering: verbatim-seq copy,
  filter of run-scoped rows, safe-cut acceptance, malformed-cut
  rejection, dangling-parkable handling (each 2.4 policy), compaction
  drop, side-table non-copy, and a step-up test is NOT needed (no
  schema change if we reuse existing tables — see §6 for the one
  optional schema touch).

## 5. Decisions — settled in discussion (all resolved)

1. **Dangling parkable call at the cut**: REJECT the branch, but only
   at unsafe cut points. Validation is per-cut, never chat-level:
   the unsafe messages are exactly those inside a "dangling window"
   (an assistant message whose parkable call's result lands after the
   cut, plus tool-result rows mid-group). Branching at ANY earlier
   message is valid — the parked state above the cut simply does not
   come along. No interruption-placeholder synthesis, no chat-level
   refusal.
2. **Messages after the cut**: never copied, period (prefix copy).
   **Compactions** ride along under an id-coverage rule: copy a
   compaction row iff EVERY tool-call id it references has its result
   at or below the cut point; otherwise leave it behind (it may
   reference post-cut results the branch does not have). "Dropping"
   a compaction loses no stored content — the compact call, its
   arguments, and the summary-bearing result are ordinary messages
   in the prefix; worst case one group of old tool results goes
   un-hidden in the branch's API view.
3. **Card links**: DROPPED. No inheritance flag. Rationale: "ask
   agent" from a card resolves to the first linked chat; a branch
   silently stealing that link would send future asks to the wrong
   conversation.
4. **Branch while the source turn is running**: ALLOW. Messages are
   append-only and the copy is of rows at-or-below the cut, so a
   live turn appending ABOVE the cut cannot race the prefix. The
   only rejection rule is the cut-validity check from (1).
5. **Title**: PREFIX, not suffix — "Branch: <source title>" — because
   chat-list text truncates on the right and a suffix never becomes
   visible. The new chat is marked classified (the guard column set to
   1) so the auto-classifier can never rename it and the prefixed
   title is durable.
6. **UI affordance** (added post-discussion): a three-vertical-dots
   icon (Heroicons `ellipsis-vertical`) floating in the TOP-RIGHT of
   every message bubble — icon only, not a button; lights up on
   hover. Whatever currently occupies the top right of a row (the
   token-usage readout on the role line) shifts left of it, and the
   icon is centered vertically in its row.
7. **Breadcrumb UI** (`branched_from` columns): deferred, not in v1.

## 6. Effort shape (for decomposing into goals later)

1. **Store branch op + cut validation** — the core; testable alone.
   No schema change required for the v1 inventory above.
2. **API route + chat_api helper + events** — thin; rides on 1.
3. **UI affordance** — hover action on bubbles, safe-point filtering,
   confirm, open-after-branch.
4. (Optional, later) `branched_from` breadcrumb columns + migration;
   link inheritance flag; adjacent positioning.

Each piece is self-contained; 1 must land first (depends_on), 2 after
it, 3 can follow 2. Rough sizes: 1 is the big one (validation rules +
park policy + tests), 2 and 3 are small-to-medium.

## 7. Bottom line

The feature is very buildable: the storage model already isolates
everything chat-scoped into two databases plus three catalogue side
tables, subagent transcripts are already cleanly separated from chat
messages by `subagent_run_id`, and the "link back to the tool call"
primitive (`subagent_runs.tool_call_id`) already exists — it is needed
for sanitization, not for cross-chat linkage. The one genuinely
subtle part is transcript validity at the cut point (tool-call groups
and the park/dangle seam), and the one sharp edge is seq handling —
both have clean, precedent-backed answers above. The only real design
decisions left are the five policy choices in §5, all of which have a
recommended v1 default.