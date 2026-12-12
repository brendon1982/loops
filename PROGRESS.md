# Goal 62 progress: Go language plugin

## Done (previous iterations)

- `tools/code/languages/go.py` — full `GoPlugin` implemented: extension
  `.go`, package `tree_sitter_go`, definition types, kind labels,
  queries (`long_function`, `todo_comment`; `bare_except` and
  `class_inheriting` intentionally omitted for Go), `wrap_try_except`
  (defer/recover idiom), `supports_decorator() -> False`,
  `validate_transform` via tree-sitter parse errors.
- `tools/code/languages/__init__.py` — GO registered in `PLUGINS`.
- `tree-sitter-go==0.25.0` installed in the environment.
- Reconnaissance of every place that must change (tests, prompts,
  docstrings) — see "Remaining work" below.

## Done (this iteration)

1. **requirements.txt**: added `tree-sitter-go==0.25.0` (pinned).
2. **Fixture**: created `tests/fixtures/code_tools/go_sample.go` —
   struct types (`Greeter`, `LoudGreeter` with embedding), methods,
   `main`, `doWork`, TODO/FIXME comments, `if err != nil` handling,
   and non-ASCII content (`héllo`, `wörld`). Verified it parses with
   no tree-sitter errors.
3. **Fixed a real bug in `GoPlugin.wrap_try_except`**: the body's
   `block` field contains a single unnamed `statement_list` node, so
   the old code treated the whole statement list as one "statement"
   and produced broken output (the reindented body was dropped and
   the closing `}` was clobbered). Fixed by descending into
   `stmt_list.children` (named children only) to get the actual
   statements, and appending the reindented body after the
   `}()` line. Verified manually: wrapping `main` in the fixture now
   produces valid Go (parses with no errors).

## Done (iteration 3)

1. **Fixed a second real bug in `GoPlugin.wrap_try_except`**:
   the emitted `}()` line was at the if-block's indent, which closed
   the *if* block and called it — the func literal's closing `}` was
   missing, so the wrapped output never parsed. Fixed the f-string to
   emit `}` (close if) at `body_indent` then `}()` (close func
   literal + call) at `indent`. Also reworked the splice to replace
   the whole `block` (from `{` through `}` inclusive; note tree-sitter
   end points are exclusive of the last char, so `+1` is needed).
   Verified: wrapping `doWork` in the fixture now produces valid Go
   (`validate_transform` returns `[]`).
2. **`tests/test_code_tools_languages.py`**: updated exact lists to
   `[".go", ".js", ".py"]` / `".go, .js, .py"`; added Go cases —
   registration (`PLUGINS[".go"]`, `plugin_for_path("foo.go")`,
   `plugin_for_extension(".go")`), partial queries (long_function +
   todo_comment present; bare_except/class_inheriting absent),
   `wrap_try_except` on the fixture (valid Go output), empty-body
   ValueError, decorator rejection, validate_transform valid + parse
   error, plugin fields, parse_source smoke test. **All 31 tests
   pass.**
3. **`tests/test_code_tools_outline.py` / `test_code_tools_symbol_at.py`**:
   updated the "supports:" assertion strings to include `.go`.
   Both suites pass (27 tests).
4. **`tests/test_code_tools_find_def.py`**: verified — already passes
   unchanged (the `.go` fixture has no `helper` symbol and parses
   cleanly, so the skipped-file count is unaffected).

## Done (iteration 4)

1. **Fixed the Go struct-name bug** (was remaining-work item 1):
   `_definition_name` now descends into the nested `type_spec` child
   when a `type_declaration` has no `name` field. Applied to all four
   copies: `tools/code/defs.py` (`definition_name`),
   `tools/code_outline.py`, `tools/code_symbol_at.py`,
   `tools/code/ts_adapter.py`. Verified: `code_outline("go_sample.go")`
   now returns `class Greeter (6-8)`, `class LoudGreeter (10-12)`,
   `method Greet (15-17)`, `method Greet (19-21)`, `function main
   (23-29)`, `function doWork (31-33)`; `code_symbol_at(..., 7)` →
   `class Greeter (6-8)`; `code_find_def("Greeter")` → `Greeter
   go_sample.go:6-8`.
2. **Verified all remaining tool behaviors on the fixture** (assert
   against these in tests):
   - `code_find_node("todo_comment", path="go_sample.go")` → 2 matches
     (lines 5, 14). Workspace-wide todo_comment includes go_sample.go.
   - `code_find_node("long_function", min_lines=1)` workspace-wide
     includes `main go_sample.go:23-29` and `doWork go_sample.go:31-33`.
   - `code_find_node("bare_except", path=...)` → "No matches for kind
     'bare_except'"; `class_inheriting` → requires `base` param.
   - `code_edit_node` dry-run on `function::main` works.
   - `code_wrap_node` try_except on `function::doWork` and
     `function::main` produces valid Go (parses cleanly); summary says
     "defer/recover(r)". Decorator transform → "error: Decorators are
     not supported in Go...".
   - **Open question**: `code_wrap_node` with `node_type="method"` on
     the fixture fails — `code_edit_node._resolve` (imported by
     `code_wrap_node`) apparently matches on raw tree-sitter node type
     (handles list shows `method_declaration::Greet`), so "method"
     never matches Go's `method_declaration`. Was mid-investigation of
     `_NODE_TYPES`/`_resolve` in `tools/code_edit_node.py` when the
     iteration ended. Check how JS maps "method" → `method_definition`
     and whether Go needs the same mapping (or whether the fixture
     should just be tested with `function` types only).
3. **Prompts updated (in sync)**: `shared/prompts.py` and
   `ralphman/settings/defaults.py` now say "Python, JavaScript, or Go
   file" / "support Python, JavaScript, and Go files". settings.json
   untouched.
4. **Stale docstrings updated**: `tools/code_find_def.py`,
   `tools/code_find_node.py` ("currently ``.py``, ``.js``, and
   ``.go``"), `tools/code_symbol_at.py` ("currently Python,
   JavaScript, and Go").
5. Probe script left at `investigations/go62/probe_method_wrap.py`
   (run with `PYTHONPATH=. python ...`).

## Done (iteration 5) — COMPLETE

1. **Resolved the method-handle question**: the real bug was that Go
   methods have no enclosing class, so `qualified_name` produced a bare
   `Greet` for both receivers (ambiguous, and `must_be_method` requires
   `::`). Added `receiver_type()` (Go method receiver type from the
   `receiver` field) and prefixed Go methods with it in `qualified_name`
   — applied to all four copies: `tools/code/defs.py`,
   `tools/code_outline.py`, `tools/code_symbol_at.py`,
   `tools/code/ts_adapter.py`. Handles are now
   `method_declaration::Greeter::Greet` / `LoudGreeter::Greet`, and
   `code_edit_node`/`code_wrap_node` resolve `method Greeter::Greet`
   correctly. Outline now shows `method Greeter::Greet (15-17)` etc.
2. **Wrote `tests/test_code_tools_go.py`** (26 tests, all passing):
   registry (incl. partial queries, no decorators), outline, symbol_at,
   find_def (struct, both-receiver methods, workspace-wide), find_node
   (todo_comment, long_function, absent kinds report no matches),
   edit_node (function/method/struct replace, unresolved-handle
   listing, non-ASCII round-trip), wrap_node (try_except on function
   and method with valid-Go assertions, custom recover var, dry-run
   no-write, decorator rejection).
3. **Full test suite green**: `tests` 295 OK, `ralphman` 106 OK,
   `test_ralph_feeder.py` 27 OK. `test_run_tests_parallel.py` has 2
   failures, verified pre-existing on the clean tree (git stash check).
4. Reverted stray harness edits to `GOAL.md` and
   `goals/goal-67-lazy-chat-window.md` (not part of this goal).

## Remaining work

None — goal complete. Committed.

## Notes

- `code_find_node`/`code_find_def` walk `supported_extensions()` from
  the registry, so workspace-wide search picks up `.go` automatically
  once registered — no tool code changes needed beyond docstrings.
- The wrap output uses 4-space indent levels (matching the fixture's
  statement indentation); the fixture uses tabs for original body
  indentation, so reindented lines get "    " + original line. This
  parses fine (verified).
- No test asserts the prompt text verbatim, so prompt edits are safe.