# Goal 52: Bound `search_file` output with a byte budget (respect `max_output`)

Depends on nothing. Goal 53 (line truncation) builds on this goal's
budget plumbing, so do this one first.

## The problem

`search_file` caps matches (`max_matches`, default 20) and context lines
(default 5) but has **no byte cap**, and it is the only core tool that never
receives the `max_output` setting (`tools/core.py` dispatch passes only
pattern/path/context_lines/max_matches/regex). Output size is roughly
`matches × (2×context+1) × line_length`, and nothing bounds the last factor.

Observed failure: a workspace-wide `search_file` matched `.ralph/*/iter-01.jsonl`
(79 MB of loop logs, single lines up to ~1.1 MB) and returned tens of
thousands of tokens in one call, gutting the chat's context window. The
header even said "matches: 5 of 9 (truncated)" while each "match" was a
multi-hundred-KB line printed in full.

Investigation write-up: `investigations/search-file-output-limits.md`.

## What to build

1. **A total byte budget in `tools/search_file.py`.** Add a `max_bytes`
   parameter (module default `DEFAULT_MAX_BYTES = 8000`, matching the
   `read_file` convention — this default is only used when no setting is
   supplied, exactly like `read_file`'s). While accumulating sections in the main loop,
   track the running byte size; when the next section would exceed the
   budget, stop and append a truncation marker that reports the true total,
   e.g. `... [output truncated at N bytes; M more matches in K files not
   shown]`. The per-file headers already report match counts, so the model
   knows to narrow the search.

2. **Flow `max_output` through `tools/core.py`.** Mirror how `read_file`
   gets `default_max_bytes=max_output`: pass the setting into `search_file`
   as the default budget, **with no additional ceiling**. The setting is
   the single source of truth — no hard-coded caps in the code. If the user
   wants bigger search results they raise `maxOutput` in RalphMan settings;
   if they want tight ones they lower it. (The tool spec description should
   mention the budget so the model knows results may be truncated.)

3. **Tests** (`tools/test_search_file.py`):
   - a search whose matches would exceed the budget is truncated at the
     budget with the marker, and the marker reports the true totals;
   - a search under the budget is returned in full, unchanged;
   - the `core.py` dispatch flows `max_output` through (extend the existing
     core dispatch tests if that is where tool wiring is asserted, otherwise
     a focused test calling `execute_tool` with `search_file`);
   - explicit `max_bytes` argument overrides the default;
   - a larger `max_output` setting raises the budget proportionally (no
     hidden ceiling).

## Constraints

- Keep the existing `max_matches` / `context_lines` semantics; the byte
  budget is an additional, independent bound.
- Do not change the tool spec's required parameters; `max_bytes` is an
  optional argument (or purely internal — your call, but document it).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- No `search_file` call can return more than its byte budget (the
  `max_output` setting, module default 8000 when no setting is supplied),
  and truncation is reported with true totals so the model can narrow the
  search.
- A workspace-wide search for a common word no longer returns more than the
  budget, even with `.ralph` logs present.