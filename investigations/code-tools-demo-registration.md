# Code tools registration demo

## Registered tools

Six Tree-sitter code tools are registered via `CODE_TOOL_SPECS` in
`tools/core/registry_names.py` (imported from their tool modules'
`TOOL_SPEC` constants) and re-exported from `tools/core/__init__.py`:

| Tool | Purpose |
| --- | --- |
| `code_outline` | list the functions/classes in a Python file |
| `code_symbol_at` | report which definition contains a given line |
| `code_search_def` | find where a symbol is defined by exact name |
| `code_search_node` | find code by shape (long functions, bare excepts, ...) |
| `code_edit_node` | replace a whole function/class by its handle |
| `code_wrap_node` | wrap a function/class body in try/except or a decorator |

## Registries

- `tools/loop_registry.py` (v1 loop): `CORE_TOOL_SPECS + CODE_TOOL_SPECS`
  — 11 tools.
- `tools/loop_registry_v2.py` (v2 loop): `CORE_TOOL_SPECS +
  CODE_TOOL_SPECS + [PROGRESS_UPDATE_TOOL_SPEC]` — 12 tools.
- Chat registry (`tools/registry.py`): unchanged — no code tools.
- Review registry: unchanged — core tools only.

Registry invariants are covered by:
- `tools/test_tools_registries.py::test_loop_registry_exposes_core_tools`
  (expected list extended with the six code tools, not weakened).
- `ralphman/loop/tests/test_api.py::test_v2_tool_list_is_core_plus_code_plus_progress_update`
  (expected sorted list extended likewise).
- `tests/test_code_tools_dispatch.py` (18 tests): registry membership in
  both loop registries, absence from the chat registry, dispatch smoke
  for all six tools against `tests/fixtures/code_tools/`, None-default
  forwarding, settings-override flow-through, and a guard that the tool
  modules' default constants are unchanged.

## Dispatch

`tools/core/dispatch.py` delegates the six `code_*` branches to
`tools/core/code_dispatch.py::_code_dispatch` (extracted to keep
dispatch.py under the 500-line guardrail). Each settings kwarg
(`code_outline_max_entries`, `code_outline_max_file_size`,
`code_search_def_max_results`, `code_search_def_max_bytes`,
`code_search_node_max_results`, `code_edit_node_max_replacement_lines`,
`code_dry_run_default`) defaults to `None`; when `None`, the tool
module's own default constant is substituted so module defaults apply
unchanged.

## Decisions

- **Intent (`tools/intent.py`)**: no changes. Unknown tool names fall
  back to `other:<name>` with an exact-args hash in `operation_key`,
  which is acceptable for the code tools; adding intent signatures was
  not required by the `registry_names.py` docstring contract.
- **Settings channels**: no new `codeTools*` fields were invented in
  `ralphman/settings/defaults.py`, `ralphman/loop/settings.py`, or
  `ralph/cli.py`. Dispatch kwargs default to `None`, so the tool
  modules' defaults apply; settings wiring can be added later without
  touching dispatch.
- **Existing tool behavior**: unchanged. No existing `TOOL_SPEC` was
  modified; the full suite (1692 python tests + 18 js files) passes.

## Final prompt-guidance text

`shared/prompts.py` `DEFAULT_PROMPT` (twelve tools incl.
`progress_update`) and `ralphman/settings/defaults.py` `loopPrompt`
(eleven tools) both gained the six tool descriptions plus this
guidance paragraph:

> For Python files, prefer the Tree-sitter code tools over text
> search: to understand a file's structure (what functions/classes it
> contains), use `code_outline` instead of reading the whole file; to
> find where a symbol is defined, use `code_search_def`; to find code by
> shape (long functions, bare excepts), use `code_search_node`; to check
> what a line belongs to, use `code_symbol_at`. To edit a function or
> class, prefer `code_edit_node` over `edit_file` — it addresses the
> whole definition, not exact text; the order is `code_outline`
> (locate) -> `code_edit_node` (edit) -> `code_symbol_at` (verify
> context). `search_file` and `read_file` remain the fallback for
> non-Python files and plain text search.

`LEGACY_LOOP_PROMPT` and `ralph/prompts.py` (v1, frozen) were not
touched.