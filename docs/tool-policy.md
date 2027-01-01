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

**The one existing post-render seam** was in the board branch of
`execute_tool`: `result = truncate_board_result(result,
max_board_tool_chars)`, delegating to
`tools/support/hedge_truncation.py::truncate_hedged` — char-based,
1/3 head / 2/3 tail, whole-line seams, marker arithmetic
(`len(head) + len(tail) <= max_chars`). It has since been replaced by
the policy chain (§3): the board branch renders, and a single wrap
point runs the chain over every outcome. `truncate_hedged` remains
the engine; its callers today are
`tools/file_tools/run_command.py` (the tool-local cut) and
`tools/core/tool_policy.py::ResultCeilingPolicy` (the chain member).

> Note: the sections below describe the pre-implementation inventory
> and design as settled; the implemented shape is summarized in
> §7 (Implementation status).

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
| compact summary cap | `compact` (summary text) | chars | post + input validation | `compactSummaryMaxChars` (8000) | `chat_support/compact.py` L79 `MAX_SUMMARY_CHARS`; chat resolves the flat key only (`chat_engine/compact_fn.py`) — the block's `tools.compact` key never feeds the input cap |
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
- Read-side mapping (`tools/core/tool_policy.py::build_result_ceiling`):
  the `toolPolicy` block wins per key; the flat keys
  (`boardToolMaxChars` → `resultCeiling.chars`, `maxOutput` →
  `resultCeiling.tools.run_command`, `compactSummaryMaxChars` →
  `resultCeiling.tools.compact`) are honored until normalized. A
  chain built without any configuration keeps today's behavior (the
  cross-tool default `None`: uncapped).

### Factory injection

`make_execute_tool(..., policy_chain: list[ToolPolicy] | None = None)`
replaces the limit-kwarg sprawl **for result caps only**:

- The chain is built once per registry (chat / subagent / loop) from
  the resolved settings and injected at `make_execute_tool` time —
  the kwargs block at `loop/tool_calls.py` L185–240 stops carrying
  `max_board_tool_chars` and the progress-read ceiling; those become
  chain members. **Implemented deviation:** `compact_summary_max_chars`
  stays a dispatch kwarg in every engine — it is the compact tool's
  INPUT-VALIDATION cap (the model's over-long summary argument is
  refused with the cap named; `_validate_summary`), a cap on the
  argument, not a post-render truncation — and the flat
  `compactSummaryMaxChars` setting is its single source: the chat
  resolver reads the flat key only, never the block. The chain still
  governs the compact tool's RESULT text through the `tools.compact`
  override; the two surfaces are distinct and coexist.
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
| `compactSummaryMaxChars` (8000) | summary cap | stays flat (input-validation cap + chain fallback) | the flat key is the compact tool's INPUT cap and its single source (the chain still reads it as the compact RESULT ceiling fallback); the settings view has no field for `toolPolicy.resultCeiling.tools.compact` — the key stays output-only if present in a settings file (§3) |
| *(hard constant)* 400 | event/transcript row cut | `toolPolicy.resultCeiling.tools.goal_events` (+ `subagent_transcript`) | promoted |
| `maxOutput` via `progress_max_read` | loop progress-read cap | `toolPolicy.progressRead.chars` | block added; kwarg removed. **Implemented deviation:** the member is not yet wired — `progress_update` read mode is uncapped until a second member consumes `toolPolicy.progressRead` (the loop and chat disagree on the value today; see §5). |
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
   resolver checks the block first, per key. The one exception is the
   compact INPUT cap: the model's summary argument is validated
   against the flat `compactSummaryMaxChars` key alone; the block's
   `tools.compact` key truncates the rendered result only (§3).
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

- Chain seam: `tools/core/dispatch.py::make_execute_tool` — the
  factory takes `policy_chain` (the `ToolPolicyChain` built from the
  resolved settings); a per-call `policy_chain` kwarg overrides the
  baked chain, and one `_finish` wrap point runs the chain over EVERY
  outcome the closure returns — branches never decide whether their
  result is policy-relevant.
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

## 8. Implementation status

Implemented shape (this doc's blueprint, with the deviations called
out inline above):

- Chain: `tools/core/tool_policy.py` — `PolicyContext` (engine,
  settings, open `extra` map), the `ToolPolicy` member contract
  (`name` / `applies` / `apply`), `ToolPolicyChain` (add/remove by
  name/run in order; a raising member is logged and treated as
  pass-through; a `None` return keeps the previous outcome), and
  `ResultCeilingPolicy` (cross-tool char ceiling via
  `truncate_hedged`; per-tool override map; `None` = explicit opt-out;
  the marker names the setting the ceiling read).
- Read-side mapping: `build_result_ceiling(settings, engine,
  flat_fallbacks)` — block wins per key; `flat_fallbacks` carries the
  resolved flat-key view for engines whose settings are a dataclass
  (loop, subagent); the chat path reads the settings dict directly.
  `build_default_chain(engine, settings, flat_fallbacks)` is the
  factory each registry calls; future members append there.
- Seam: `make_execute_tool(..., policy_chain=None)` bakes the chain;
  every return runs through one `_finish` wrap. Removed kwargs:
  `max_board_tool_chars` (dispatch), `progress_max_read` and
  `compact_summary_max_chars` (host_dispatch). Kept:
  `compact_summary_max_chars` as the input-validation kwarg (§3
  deviation), every gate/size kwarg.
- Settings: `toolPolicy` block in `DEFAULTS` + validation
  (`resultCeiling.chars` / `resultCeiling.tools` / `progressRead.chars`,
  floor 1000, `null` disables); flat keys kept readable; loop and
  subagent `Settings` carry a `tool_policy` projection; the parity
  gate exempts `toolPolicy` (chat-only surface for now).
- Tests: `tools/tests/test_tool_policy_chain.py` (composition
  contract), `tools/feature_board/test_board_result_truncation.py`
  (member arithmetic, read-side mapping, dispatch-level
  cross-tool coverage).

## 9. Settings UI: the flat-fields-mapping pattern

The settings view surfaces the block as a "Tool policy" section of
flat `<stylized-field>` elements mapped to nested block paths — the
minimal pattern, deliberately NOT a generic nested-form renderer:

- `static/js/settings-policy.js` owns the mapping: `TOOL_POLICY_FIELDS`
  (el key <-> camelCase field name), `readToolPolicy()` (block ->
  fields, render side), `collectToolPolicy()` (fields -> block, save
  side), and the client validation rules mirroring the server's
  `_clean_ceiling*` checks verbatim.
- An empty field is an explicit `null` override ("no override, the
  flat key applies"), matching the chain's read-side fallbacks;
  the number control's empty-normalization (0) never leaks into the
  block because the raw control value decides the mapping.
- Superseded flat fields (`boardToolMaxChars`, `maxOutput`,
  `compactSummaryMaxChars`) keep their fields and validation; the
  board/run_command hint lines name the policy-block equivalent. The
  compact summary field's hint says the opposite on purpose: the flat
  key is the tool's input cap, and the block's `tools.compact` key
  (output truncation) has no UI field at all.
- Python coverage: `ralphman/tests/settings/test_settings_tool_policy.py`
  (block validation rules), `test_settings_persistence.py` (block
  round-trip; a legacy file loads with the block at its defaults and
  the flat keys untouched).