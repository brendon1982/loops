# Investigation: does `search_file` respect output limits, and why does it blow up the context?

Date: this chat
Question: "The new search_file tool seems to have no limits and will happily blow
the context window. Does it respect the max-output setting? Do other tools have
output limits? Why might search_file blow the output? Do we need settings to
limit it?"

## 1. What limits exist today, tool by tool

The codebase convention is a `max_output` setting (`--max-output` /
`RALPH_MAX_OUTPUT`, default 8000 B, configurable in RalphMan settings as
`maxOutput`, currently 102400 in `ralphman/settings.json`). It is threaded
through `execute_tool(...)` in `tools/core.py`. Who actually uses it:

| Tool | Cap | Honors `max_output`? |
|---|---|---|
| `run_command` | head+tail truncation at `max_output` bytes (`tools/run_command.py:187-192`) | **Yes** |
| `read_file` | `max_bytes`, defaults to `max_output` (`tools/core.py:474-478`, `tools/read_file.py`) | **Yes** |
| `write_file` | `max_write_size` (default 1 MB) — input cap, not output | n/a |
| `edit_file` | `max_hunks` — input cap | n/a |
| `progress_update` | `max_read_size` (default 8000 chars) | own cap |
| `board_query` | row limit (default 100, max 500) | own cap |
| **`search_file`** | **`max_matches` (default 20) + `context_lines` (default 5) only** | **No — never receives `max_output`** |

So yes: your memory is right. There is an output-limit setting, and
`search_file` is the one core tool that ignores it. In `tools/core.py:488-498`
the dispatch passes only `pattern`, `path`, `context_lines`, `max_matches`,
`regex` — `max_output` is not a parameter of `search_file()` at all
(`tools/search_file.py:158-166`).

## 2. Why `search_file` can still produce enormous output

The cap is on **match count**, not on **bytes**. Output size is roughly:

```
max_matches × (2 × context_lines + 1) × average_line_length
```

With defaults that's 20 × 11 = 220 lines — fine for source code. But nothing
bounds any of the multipliers:

1. **Long lines.** The tool is line-oriented; a single "line" can be a whole
   minified JS bundle, a JSONL event, or a base64 blob. 20 matches of a
   100 KB line = 2 MB of output.
2. **The model can raise the caps.** `max_matches` and `context_lines` are
   tool *arguments* with no upper bound — the model can pass
   `max_matches=10000, context_lines=50` and the tool obliges.
3. **Directory recursion hits data files.** `SKIP_DIRS` is only
   `{.git, __pycache__, node_modules}`. There is no extension filter, no
   max-file-size filter, and no skip list for log/data directories. The
   workspace root contains `.ralph/` — **79 MB of JSONL loop logs across 259
   run folders, with single lines up to 1.1 MB** (measured). A workspace-wide
   search for a common word like "settings" or "max" matches those logs
   instantly.
4. **No total byte budget.** Even with modest per-match windows, 20 matches
   across many files with long lines has no aggregate ceiling.

### Live evidence (this very chat)

A single `search_file(pattern="maxOutput")` with default settings matched
`.ralph/*/iter-01.jsonl` and returned **tens of thousands of tokens** — the
tool reported "matches: 5 of 9 (truncated)" per file, but each "match" was a
multi-hundred-KB JSONL line printed in full with 5 lines of context. One
search, one call, context window gutted. This is exactly the failure mode
reported.

## 3. Recommended fixes

Ordered by cost/benefit:

1. **Add a total byte cap to `search_file`** (the real fix). Follow the
   `run_command` convention: accumulate sections until the result would
   exceed a budget, then stop and append a truncation marker reporting the
   true total ("... [output truncated: N more matches in M files]").
   Default the budget from `max_output` (pass it through `core.py` like
   `read_file` does via `default_max_bytes`), with a sane floor (e.g. 8000 B)
   so a huge `maxOutput` setting doesn't make search unbounded.
2. **Skip or cap huge files.** Skip files above a size threshold (e.g. 1 MB)
   or lines above a length threshold (e.g. truncate each printed line to
   ~500 chars with a marker). This alone would have prevented the `.ralph`
   blowup.
3. **Extend `SKIP_DIRS`** with known data/log directories (`.ralph`,
   `goals`?) or, better, an ignore mechanism (respect `.gitignore`-style
   patterns, or a `search_ignore` setting).
4. **Clamp the model-supplied arguments**: cap `max_matches` (e.g. ≤ 200) and
   `context_lines` (e.g. ≤ 50) instead of trusting the model.
5. **Settings exposure (optional):** if a dedicated knob is wanted, add
   `searchMaxBytes` / `searchMaxMatches` to `ralphman/settings.py` DEFAULTS +
   `build_ralph_args` + the settings form, mirroring how `maxWriteSize` was
   added. But (1)+(2) make this mostly unnecessary — the existing
   `maxOutput` setting is the natural budget source.

Minimal patch sketch: in `tools/search_file.py`, add a `max_bytes` parameter
(default `DEFAULT_MAX_BYTES = 8000`), track `len(sections)` in bytes inside
the loop, break when exceeded, and emit
`"... [truncated at N bytes; M more matches not shown]"`. In `tools/core.py`,
pass `max_bytes=max_output` (or `min(max_output, 8000)`).

## 4. Answer to "do we need settings to limit this?"

Not a new setting, strictly. The tool just needs to (a) respect the existing
`max_output` budget like `run_command` and `read_file` already do, and
(b) stop treating "20 matches" as a byte bound. A dedicated setting is a
nice-to-have follow-up, not the fix.