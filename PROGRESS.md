# Progress — Goal 61: Workspace-aware language plugin loading

## Done (previous iterations, uncommitted in working tree)

- `tools/code/languages/workspace.py`: `WorkspaceLanguageRegistry(workspace,
  extensions=None)` with `plugin_for_path`, `plugin_for_extension`,
  `supported_extensions`, `supported_extensions_text`,
  `missing_package_message`, plus `default_extensions()`. `None` extensions =
  all registered plugins. Exported from `tools/code/languages/__init__.py`.
- `tools/code/ts_languages.py`: `workspace_registry_for(workspace, extensions)`
  and `unsupported_language_message(tool_name, ext, registry=None, hint="")`
  (workspace-scoped extension list; distinguishes "registered globally but not
  enabled in this workspace" → suggests `codeToolsWorkspaceLanguages` from
  "not registered at all").
- Lazy loading: `ts_adapter.py` raises `MissingLanguagePackageError`
  ("Language support for .rs requires tree-sitter-rust. Install it with: pip
  install tree-sitter-rust") when `importlib.import_module(spec.package)` fails;
  `parse_file` accepts optional `spec`; `ts_cache.get_tree` accepts optional
  `spec` and forwards it.
- Six tool modules (`code_outline`, `code_symbol_at`, `code_find_def`,
  `code_find_node`, `code_edit_node`, `code_wrap_node`): each takes
  `registry=None`; with a registry, spec resolution uses
  `registry.plugin_for_path(target)` and unsupported-extension errors go
  through `unsupported_language_message(TOOL_NAME, ext, registry, hint=...)`;
  `get_tree`/`_search_file` receive the spec; `MissingLanguagePackageError`
  caught → `error: <message>`. `_iter_source_files` iterates
  `registry.supported_extensions()` when a registry is given. Without a
  registry, behavior is unchanged.
- `tools/core/code_dispatch.py`: `code_workspace_languages` keyword; builds
  `registry = workspace_registry_for(workspace, code_workspace_languages)` once
  and passes `registry=registry` to all six tool branches.
- `tools/core/dispatch.py`: `code_workspace_languages: list | None = None`
  keyword added and forwarded to `_code_dispatch`.
- `ralphman/loop/settings.py`: `code_workspace_languages: list | None = None`
  field added.

## Done this iteration

- **Settings plumbing complete**:
  - `ralphman/settings/defaults.py`: `"codeToolsWorkspaceLanguages": None`
    added to `DEFAULTS` (after `codeEditNodeMaxReplacements`).
  - `ralphman/settings/validation.py`: validates as list-of-non-empty-strings
    or `None` (mirrors `searchSkipDirs` block; `None` passes through).
  - `ralphman/scheduler_service/loop_runner.py::_build_loop_settings`:
    `code_workspace_languages=data.get("codeToolsWorkspaceLanguages")`.
  - `ralphman/coordinator/defaults.py::_build_loop_settings`:
    `code_workspace_languages=settings.get("codeToolsWorkspaceLanguages")`.
  - `ralphman/agent/runner.py::_execute_calls` and `ralphman/loop/steps.py`:
    pass `code_workspace_languages=state.settings.code_workspace_languages`
    into `execute_tool`.
  - `ralphman/tests/test_settings_parity.py`: `"code_workspace_languages"`
    added to `EXEMPT` (v2-only knob). `ralphman/settings/args.py` and `ralph/`
    untouched (frozen CLI flag list test).
- **Fixed circular import**: `tools/code/languages/workspace.py` imported
  `PLUGINS`/`plugin_for_extension` from `tools.code.languages` at module level
  while `__init__.py` imports `workspace` — broke every import of the tools
  package. Fixed by moving those imports inside the functions that use them
  (`__init__`, `plugin_for_path`, `default_extensions`).
- **Tests run and passing** (all verified this iteration):
  - `python -m unittest ralphman.tests.test_settings_parity` — OK (2 tests).
  - `tests.test_code_tools_dispatch`, `test_code_tools_outline`,
    `test_code_tools_symbol_at`, `test_code_tools_find_def`,
    `test_code_tools_find_node`, `test_code_tools_edit_node`,
    `test_code_tools_wrap_node`, `test_code_tools_languages`,
    `test_code_tools_foundation` — OK (161 tests).
  - `tests.test_code_tools_js`, `tests.test_code_tools_plugins_e2e` — OK
    (33 tests).
  - `ralphman.tests.test_code_tools_settings`, `ralphman.tests.test_settings_args`
    — OK (23 tests).
  - Import smoke test of settings/dispatch/runner modules — OK.

## Verified API facts for writing the new tests

- Tool signatures: `code_outline(path, workspace, ..., registry=None)`,
  `code_symbol_at(path, line, workspace, registry=None)`,
  `code_find_def(name, workspace, path=None, ..., registry=None)`,
  `code_find_node(kind, workspace, path=None, ..., registry=None)`,
  `code_edit_node(path, ..., workspace, ..., registry=None)`,
  `code_wrap_node(path, ..., workspace, ..., registry=None)`.
- Dispatch: `make_execute_tool(TOOLS)` → `execute_tool(name, arguments,
  workspace=..., shell=..., shell_kind=..., timeout=..., max_output=...)`
  (see `tests/test_code_tools_dispatch.py` for the exact call pattern;
  `detect_test_shell()` helper there).
- `LanguagePlugin` is a plain class (no ABC enforcement); a fake plugin can
  subclass it and set `extension`, `package`, `language_fn`,
  `definition_types`, `kind_labels`. `MissingLanguagePackageError(extension,
  package)` message format confirmed in `ts_adapter.py`.
- Fixtures: `tests/fixtures/code_tools/` (`sample.py`, `defs_sample.py`,
  `broken.py`, JS fixtures). Existing tests copy fixtures into a temp
  workspace dir.
- `ralphman/static/js/settings.js` + `ralphman/tests/settings.test.js` list
  codeTools keys but are not covered by Python tests; optional, skip.

## Done this iteration (final)

- **New test file** `tests/test_code_tools_workspace_registry.py` (18 tests,
  all passing):
  - `RegistryRestrictionTests`: restricted extension list, normalization
    ("py"/"PY"/".py"), empty list, default registry includes `.py`+`.js`,
    `workspace_registry_for`, `missing_package_message`.
  - `UnsupportedLanguageMessageTests`: workspace-scoped extension list +
    `codeToolsWorkspaceLanguages` suggestion for globally-registered-but-
    disabled extensions; distinct message for unregistered extensions.
  - `ToolWorkspaceScopingTests`: `code_outline`, `code_symbol_at`,
    `code_edit_node`, `code_wrap_node` reject a disabled language with the
    workspace-scoped error; `code_find_def`/`code_find_node` workspace-wide
    searches never yield disabled-extension files (verified with a temp
    `js_only.js` fixture; the same search with the full registry finds it).
  - `LazyLoadingTests`: registry construction + plugin lookup import no
    `tree_sitter_*` module; `get_tree(path, spec)` with a fake plugin whose
    package is bogus raises `MissingLanguagePackageError` with the
    "pip install" hint; `code_outline` surfaces it as `error: Language
    support for .fake requires ...`.
- **Bug fix found by the tests**: `unsupported_language_message` used
  `registry.plugin_for_extension(ext)` to decide "registered globally but
  disabled" — but that method respects the workspace restriction and always
  returned None for disabled extensions, so the message wrongly said "No
  language plugin is registered". Added
  `WorkspaceLanguageRegistry.is_registered(ext)` (checks the global registry
  only) and switched `ts_languages.unsupported_language_message` to use it.
- **Full suite green**: `python run_tests.py` → VERDICT: PASS
  (python: 138 modules, 1793 tests, 0 failures; js: 18 files, 0 failed).
  Includes `tests/test_file_size_guardrail.py` (no file >500 lines).

## Next step

None — goal 61 is complete. Commit and finish.

## Notes / gotchas

- `tests/test_file_size_guardrail.py`: no file >500 lines, empty allowlist.
  `tools/core/dispatch.py` is ~460 lines — keep additions minimal there.
- Existing tests call tools directly without a registry — `registry=None`
  defaults to global behavior; all confirmed green this iteration.
- `ts_queries.query_for` uses global `PLUGINS`; fine to leave (tools use
  `spec.queries()` directly).
- `ralphman/scheduler_service/loop_runner.py` imports top-level `paths`, which
  only resolves when run from the scheduler's sys.path — import it via the
  test suite, not a bare `python -c` from the repo root.