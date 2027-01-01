# Tool output-cap policy: inventory, chain schema, migration map

Design blueprint for the future **tool policy layer** — a
chain-of-responsibility over every tool result. This doc is the input
the implementation goals consume: it inventories every cap in the
repo, classifies each one, specifies the policy-chain schema and its
config shape, and maps every flat limit setting to its future home.

No code changes ship with this doc; the anchors below are exact as of
writing (line numbers may drift — names are the durable identifiers).

## 1. The dispatch choke point

Every tool result in the system is built by one factory:
`tools/core/dispatch.py::make_execute_tool()` (lines 72–482) returns
the `execute_tool(name, arguments, **kwargs) -> ToolOutcome` closure.
The closure's signature (lines ~98–142) carries **~17 individual limit
kwargs** — `max_output`, `max_write_size`, `max_hunks`,
`read_image_max_size`, `search_*`, `code_*`, `query_limit`,
`search_limit`, `max_board_tool_chars`, `progress_max_read`,
`compact_summary_max_chars`. Each branch forwards its knobs to the
tool function and wraps the rendered string in a `ToolOutcome`
(`tools/core/outcome.py`: `result`, `images`, `exit_code`, ...).

Call sites that build a registry / call the closure:

| Path | Where | Notes |
| --- | --- | --- |
| Chat registry | `tools/chat_support/chat_registry.py` (~L94) | `make_execute_tool(_ALL_SPECS, board_tools=True)`; settings threaded per call via `src/ralphman/chat_api/turns.py` (L44–80) → `chat_engine/tools_fn.py` (L133) → `chat_engine/turn.py` (L180) |
| Subagent registry | `tools/chat_support/subagent_registry.py` (~L96) | same factory; settings via `src/ralphman/subagent/tool_dispatch.py` (L206) → `tools_exec.py::registry_kwargs` (L80–120). Passes **no** board kwargs; `max_output` defaults to 8000 (`subagent/settings.py` L68, L163) |
| Loop engine | `src/ralphman/loop/tool_calls.py` (L185–240) | one big kwargs block straight from the `Settings` dataclass (`ralphman/loop/settings.py`) |

**The one existing post-render seam** is in the board branch of
`execute_tool`: `result = truncate_board_result(result,
max_board_tool_chars)` (L418; helper in
`tools/core/board_dispatch.py`), which
delegates to `tools/support/hedge_truncation.py::truncate_hedged` —
char-based, 1/3 head / 2/3 tail, whole-line seams, marker arithmetic
(`len(head) + len(tail) <= max_chars`). `truncate_hedged` today has
two callers: `tools/file_tools/run_command.py` (L252–263) and the
board ceiling. This helper is the first chain member's engine.

## 2. Cap inventory

Verified by reading every module. **Unit** is what the cap measures;
**seam** is where enforcement happens:

- **post** = post-render truncation of the rendered result string
- **accum** = budget enforced while accumulating output (pre-render)
- **gate** = pre-call/input constraint; over-limit is an *error*, not
  a truncation
- **row** = per-row / per-call count clamp

### RESULT caps (post-render — policy-chain candidates)

| Cap | Tool(s) | Unit | Seam | Setting | Enforcement |
| --- | --- | --- | --- | --- | --- |
| `maxOutput` | `run_command` | chars | post | `maxOutput` (102400) | `run_command.py` L252–263, `truncate_hedged` |
| `maxOutput` | `read_file` | **bytes** | post | `maxOutput` via `default_max_bytes` (arg `max_bytes` wins) | `read_file.py` L108–118, encode-cut + marker header |
| `maxOutput` | `search_file` | **bytes** | accum | `maxOutput` via `default_max_bytes` | `search_file.py` L249–283, stops accumulation |
| `codeSearchDefMaxBytes` | `code_search_def` | **bytes** | accum | `codeSearchDefMaxBytes` (102400) | `code_search_def.py` L239–250, drops trailing lines |
| `boardToolMaxChars` | every board/feature tool | chars | post | `boardToolMaxChars` (32000, `None` disables) | `dispatch.py` board branch → `truncate_board_result` |
| `compactSummaryMaxChars` | `compact` (summary text) | chars | post | `compactSummaryMaxChars` (8000) | `chat_support/compact.py` L79 `MAX_SUMMARY_CHARS` |
| `MAX_PAYLOAD_CHARS` | `goal_events`, `subagent_transcript` | chars | row | *(none — hard constant 400)* | `board_insight/events.py` L33–34; `subagent/transcript.py` L92–93 |
| progress read cap (`max_read_size`) | `progress_update` (read mode) | chars | post | *(loop passes `maxOutput`; chat passes nothing → 8000 default)* | `feature_board/progress_update.py` L124; `host_dispatch.py` L89 conditional kwarg |

Unit inconsistency to flag for implementers: three caps that share the
`maxOutput` setting measure **bytes** (`read_file`, `search_file`) or
accumulate before render, while `run_command` and the board ceiling
measure **chars**. A cross-tool char ceiling (the first policy
member) cannot reuse these knobs as-is — see §5.

### PER-ROW / PER-CALL gates (count clamps, mostly hard-coded)

| Cap | Tool(s) | Default / max | Setting |
| --- | --- | --- | --- |
| `MAX_QUERY_LIMIT` | `board_query` | default 100 / max 500 | default via `boardQueryLimit`; clamp hard (`board_query.py` L57) |
| `MAX_SEARCH_LIMIT` | `board_search` | default 20 / max 100 | default via `boardSearchLimit`; clamp hard (`board_search.py` L51) |
| `MAX_LIST_LIMIT` | `goal_list`, `feature_list` | 50 / 200 | none |
| `MAX_HISTORY_LIMIT` | `goal_read` history | 10 / 50 (`goal_specs.py` L30–31) | none |
| `MAX_HISTORY_LIMIT` | `board_history` | 50 / 200 (`board_insight/support.py` L14–15) | none |
| `MAX_EVENTS_LIMIT` | `goal_events`, `subagent_transcript` | 100 / 500 (`support.py` L18–19) | none |
| `searchMaxMatches` / `searchContextLines` / `searchLineMaxChars` | `search_file` | 20 / 5 / 500 chars | settings; model's per-call args win |
| `codeOutlineMaxEntries` | `code_outline` | 50 entries | setting |
| `codeSearchDefMaxResults` | `code_search_def` | 20 | setting |
| `codeSearchNodeMaxResults` | `code_search_node` | 20 | setting |

Defaults are injected at the dispatch seam via
`_board_dispatch_with_limits` (`board_dispatch.py`) — the injected
value is clamped with `min(value, MAX_*)`, so a settings value can
never exceed the module clamp. Row limits stay **tool-local** (they
decide how much data the tool fetches, not how big its rendering is);
they are *not* policy-chain members, but the chain must not fight
them.

### SIZE / GATE caps (input constraints — stay flat settings)

These constrain **input**, not the result, and return errors rather
than truncating. They are deliberately excluded from the policy
chain and keep their flat settings forever:

| Cap | Tool(s) | Unit | Behavior | Setting |
| --- | --- | --- | --- | --- |
| `maxWriteSize` | `write_file` | bytes | error | `maxWriteSize` (1 MB) |
| `maxEditHunks` | `edit_file` | hunk count | error | `maxEditHunks` (50) |
| `readImageMaxSize` | `read_image` | bytes | error (guard) | `readImageMaxSizeMB` (10) |
| `codeToolsMaxFileSize` | `code_outline` | bytes | error | `codeToolsMaxFileSize` (1 MB) |
| `codeEditNodeMaxReplacements` | `code_edit_node` | new_text lines | error | `codeEditNodeMaxReplacements` (50) |
| `searchSkipDirs` | `search_file` | dir names | behavior | `searchSkipDirs` |
| `chatImageMaxSizeMB` | chat send route | MB | route gate | `chatImageMaxSizeMB` (10) |

### Prompt-side caps (not tool results — out of the chain's scope)

| Cap | Unit | Setting / constant |
| --- | --- | --- |
| progress record in system prompt | chars | `progressPromptLimit` (20000), `loop/progress_store.py::read_for_prompt` |
| injected prompt files | chars/file | `promptFileLimit` (8000), `chat_engine/system_prompt.py` L90 |
| `read_skill` file size | chars | `DEFAULT_MAX_SKILL_CHARS` (200000, `shared/skills.py` L106) — no setting |
| `LABEL_MAX_CHARS` (subagent label) | chars | 80, hard (`subagent/spawn.py` L48) — input trim, not result |

## 3. Classification rule

> A cap belongs to the **policy chain** iff it measures the *rendered
> result string* after the tool produced it (post/accum truncation of
> `ToolOutcome.result`). Everything else — input gates, file-size
> gates, row counts that shape what the tool fetches, prompt assembly
> — stays a flat setting.

Row-count clamps are a gray zone with a clear resolution: they stay
tool-local because they are fetch-shaping (they bound the query, not
the rendering). The result ceiling chain runs *after* them and composes
freely: a query already limited to 100 rows that renders 40 KB still
hits the char ceiling.

## 4. Policy-chain schema (design only)

### Contract

```python
# Proposed shape — not implemented.
class ToolPolicy:
    name: str
    def applies(self, tool_name: str, ctx: PolicyContext) -> bool: ...
    def apply(self, outcome: ToolOutcome, ctx: PolicyContext) -> ToolOutcome: ...
```

- A **chain** is an ordered `list[ToolPolicy]`. The dispatch choke
  point runs the members in order over the `ToolOutcome` the tool
  branch produced, before returning:

```
tool branch -> ToolOutcome -> policy[0] -> policy[1] -> ... -> return
```

- Members are **composable**: each returns a (possibly new) outcome;
  no member knows about the next. Adding/removing a member is adding/
  removing one list entry.
- Members are **conditionally applicable** via `applies()` — per tool
  name, per engine/registry (the `PolicyContext` carries engine), per
  call. A member that does not apply returns the outcome untouched.
- Members **may only touch `outcome.result`** (the string). The
  `images` field and `exit_code`/`timed_out` metadata are opaque to
  result policies — image-size gates live pre-call, in the tools.

### First member: ResultCeilingPolicy

A cross-tool **char ceiling** over the rendered result, implemented
with the existing `tools/support/hedge_truncation.py::truncate_hedged`
(the same helper the board branch uses today). Behavior:

- Applies to every tool by default; `applies()` returns `False` for
  tools with a per-tool override ceiling of `None` (explicit opt-out).
- The marker names the setting (existing `marker_template` /
  `marker_setting_name` contract), so a truncated result still says
  which cap bit.
- This member *replaces* the board-only `truncate_board_result` call
  in the board branch (same helper, same arithmetic, general scope).
  It composes with the per-tool caps that stay tool-local
  (`run_command` keeps its own hedge cut under its override — see §5).

### Factory injection

`make_execute_tool(..., policy_chain: list[ToolPolicy] | None = None)`
replaces the limit-kwarg sprawl **for result caps only**:

- The chain is built once per registry (chat / subagent / loop) from
  the resolved settings and injected at `make_execute_tool` time —
  the kwargs block at `loop/tool_calls.py` L185–240 stops carrying
  `max_board_tool_chars`, `compact_summary_max_chars`, and the
  progress-read ceiling; those become chain members.
- The remaining kwargs (write size, hunk gate, image gate, search
  knobs, code-tool knobs) stay exactly as they are — they are gates
  and tool-local knobs, not policy.
- `None` keeps today's behavior (no chain) so direct callers and tests
  are unaffected during migration.

### Future members (paragraph only — out of scope)

Permissions/authorization members slot into the *same* seam with the
same contract: a member whose `applies()` matches a tool/engine
decides first (chain order puts decision members before mutation
members), either returning an error `ToolOutcome` or modifying the
result (e.g. redaction). The seam needs no knowledge of them beyond
the list; request-side policies (pre-call, e.g. argument validation)
would need a second seam at the top of `execute_tool` — deliberately
not designed here.

## 5. Config shape: the `toolPolicy` settings block

A nested dict in `DEFAULTS` (`src/ralphman/settings/defaults.py`),
resolved once per registry into a chain:

```jsonc
"toolPolicy": {
  "resultCeiling": {
    "chars": 32000,          // cross-tool default; null disables
    "tools": {               // per-tool overrides (chars, or null = no ceiling)
      "run_command": 102400,
      "compact": 8000,
      "goal_events": 400     // today's hard MAX_PAYLOAD_CHARS, promoted
    }
  },
  "progressRead": {
    "chars": 102400          // loop-side progress-read ceiling
  }
}
```

Rationale for the shape:

- **Default + per-tool overrides** is the minimum that preserves
  today's divergent values (`run_command` 102400 vs board 32000 vs
  event rows 400) under one mechanism; a single flat number cannot.
- The block is **ordered-member-oriented**: each top-level key is a
  chain member's options; the chain order is fixed in code
  (resultCeiling first; future members append), not user-configurable
  — order is policy logic, not user data.

### Decisions on the ambiguous knobs

- **`maxOutput` → `toolPolicy.resultCeiling.chars` for
  `run_command` only; keep it flat for `read_file` / `search_file`.**
  Justification: `run_command`'s cap *is* a post-render char ceiling
  (same helper, same unit as the chain); `read_file`/`search_file`
  caps are byte budgets enforced inside the tool during read/search
  (encode-cut, accumulation stop) — re-expressing them as a
  post-render chain member would change where the marker lands and
  double-count against the ceiling. They become per-tool
  *delegating* cases: the chain's `run_command` override reads
  `maxOutput`, and the byte-budget knobs stay where they are.
- **`MAX_PAYLOAD_CHARS` (400) becomes a per-tool override**
  (`resultCeiling.tools.goal_events` / `subagent_transcript`), keeping
  the constant as the fallback. It is a per-row cut, but applying it
  post-render through the ceiling produces the same visible behavior
  and removes a hard-coded constant from tool internals.
- **The progress-read ceiling gets its own member** (`progressRead`)
  rather than folding into `resultCeiling`: the loop and chat engines
  disagree today (loop passes `maxOutput`; chat passes nothing and
  gets the 8000 module default), and the cap is about a stored record,
  not the tool's rendering. Folding it in would force one value where
  two exist.

## 6. Migration map

### Flat settings → policy-block paths

| Setting | Today | Future home | Status |
| --- | --- | --- | --- |
| `boardToolMaxChars` (32000) | board-branch ceiling | `toolPolicy.resultCeiling.chars` | moves |
| `maxOutput` (102400) | run_command ceiling; read_file/search_file byte default | `toolPolicy.resultCeiling.tools.run_command`; stays flat for read_file/search_file | splits |
| `compactSummaryMaxChars` (8000) | summary cap | `toolPolicy.resultCeiling.tools.compact` | moves |
| *(hard constant)* 400 | event/transcript row cut | `toolPolicy.resultCeiling.tools.goal_events` (+ `subagent_transcript`) | promoted |
| `maxOutput` via `progress_max_read` | loop progress-read cap | `toolPolicy.progressRead.chars` | moves |
| `searchMaxMatches` / `searchContextLines` / `searchLineMaxChars` | search_file fetch/print knobs | stay flat (tool-local knobs) | unchanged |
| `boardQueryLimit` / `boardSearchLimit` | row defaults (clamped) | stay flat (fetch-shaping) | unchanged |
| `maxWriteSize`, `maxEditHunks`, `readImageMaxSizeMB`, `codeToolsMaxFileSize`, `codeEditNodeMaxReplacements`, `codeOutlineMaxEntries`, `codeSearchDefMaxResults`, `codeSearchNodeMaxResults`, `codeSearchDefMaxBytes` | gates / tool-local budgets | stay flat | unchanged |
| `progressPromptLimit`, `promptFileLimit`, `chatImageMaxSizeMB` | prompt/route side | stay flat (not tool results) | unchanged |

### Compatibility story for existing `settings.json` files

**Pick: additive block + one-time normalization, flat keys honored
until normalized.** Concretely:

1. `toolPolicy` is added to `DEFAULTS`; existing settings files simply
   lack it, and resolution falls back to the flat keys (the board
   ceiling, compact cap, and progress cap keep reading
   `boardToolMaxChars` / `compactSummaryMaxChars` / `maxOutput`
   exactly as today).
2. Where both are present, **the `toolPolicy` block wins** — the
   resolver checks the block first, per key.
3. A one-time normalization step (at settings load, guarded by a
   version marker in the file) copies the flat result-cap values into
   the block and *keeps* the flat keys for now — they remain the UI /
   validation surface (`src/ralphman/settings/validation.py`, parity
   gate `src/ralphman/tests/settings/test_settings_parity.py`
   `ChannelParityTest`) until a later goal retires them.

Justification over one-shot migration: the parity gate and the
settings UI both key off flat names, and a one-shot move would break
the chat UI surface and every hand-built settings dict in tests in a
single step. The layered rule ("block wins, flat honored until
normalized") degrades safely: an old file behaves exactly as today
(step 1), a new file exercises the new path (steps 2–3), and no user
data is rewritten destructively — normalization is copy-plus-marker,
reversible by deleting the marker.

## 7. Implementation anchors (for the consuming goals)

- Chain seam: `tools/core/dispatch.py::make_execute_tool` — run the
  chain in every branch that returns a board/feature outcome, and at
  a single wrap point once branches are unified; today the only chain
  member applies where `truncate_board_result` is called (board
  branch, L418) plus the kwargs the chain replaces.
- Engine: `tools/support/hedge_truncation.py::truncate_hedged` —
  already the one contract; the chain member must not fork it.
- Config: `src/ralphman/settings/defaults.py` (`DEFAULTS`),
  `src/ralphman/settings/validation.py` (bounds table, ~L116–118),
  `src/ralphman/loop/settings.py` (engine `Settings` dataclass) and
  its parity gate `src/ralphman/tests/settings/test_settings_parity.py`.
- Call sites to re-thread: `src/ralphman/loop/tool_calls.py` (L185–240),
  `src/ralphman/chat_api/turns.py` (L44–80) →
  `src/ralphman/chat_engine/tools_fn.py` / `turn.py`,
  `src/ralphman/subagent/tools_exec.py::registry_kwargs`.
- Registry builds: `tools/chat_support/chat_registry.py` (~L94),
  `tools/chat_support/subagent_registry.py` (~L96), and the loop's
  registry construction (`ralphman/loop` settings mapping in
  `src/ralphman/server.py::_build_loop_settings`).