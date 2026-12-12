# Goal 61: Workspace-aware language plugin loading

With the language plugin architecture in place (goals 59–60), this
goal makes plugin loading workspace-aware so that different workspaces
can have different language sets, and plugins are loaded lazily.

## Context

The agent runner (`ralphman/agent/runner.py`) already has a
`workspace: Path` concept. The code tools receive `workspace` as a
parameter and resolve paths relative to it. When workspaces become
first-class (multiple codebases, each with their own language needs),
the language registry should be scoped to the workspace rather than
being a global singleton.

## What to do

### 1. Add workspace-scoped plugin registry

Create a `WorkspaceLanguageRegistry` class (or extend the existing
registry) that:

- Takes a workspace path (or a list of allowed extensions)
- Returns plugins for files within that workspace
- Supports a default set of plugins (Python + JS) that can be
  overridden per workspace

```python
class WorkspaceLanguageRegistry:
    def __init__(self, workspace: Path, extensions: list[str] | None = None):
        self.workspace = workspace
        self.extensions = extensions or list(PLUGINS.keys())
    
    def plugin_for_path(self, path) -> LanguagePlugin | None:
        """Return the plugin for a path, respecting workspace config."""
        ...
    
    def supported_extensions(self) -> list[str]:
        """Return the extensions available in this workspace."""
        ...
```

### 2. Add workspace configuration for languages

Add a way for a workspace to declare which languages it supports.
Options (pick one or combine):

- **Config file**: a `.ralph/languages.json` or similar in the
  workspace root listing allowed extensions.
- **Settings**: a new setting like `workspaceLanguages` that lists
  allowed extensions per workspace.
- **Convention**: detect languages by scanning the workspace for
  file extensions (e.g. if there are `.rs` files, enable Rust).

Recommendation: start with the settings approach (a new setting
`codeToolsWorkspaceLanguages` that defaults to all registered
plugins). This is the simplest and most predictable. A workspace
can override it in its settings.

### 3. Thread the workspace registry through tool dispatch

The tool dispatch (`tools/core/code_dispatch.py`) already receives
`workspace: Path`. Update it to:

- Create (or receive) a `WorkspaceLanguageRegistry` for the workspace
- Pass the registry (or the relevant plugin) to each tool call
- Tools use the registry instead of the global `PLUGINS` dict

This means the tool functions need a way to get the right plugin.
Options:

- **Pass the registry as a parameter**: each tool function takes a
  `registry` parameter. The dispatch creates it from the workspace.
- **Pass the plugin directly**: the dispatch resolves the plugin for
  the target file and passes it to the tool. Simpler but less
  flexible for workspace-wide searches.

Recommendation: pass the registry. Workspace-wide searches
(`code_find_def`, `code_find_node`) need to iterate multiple
extensions, so they need the full registry, not just one plugin.

### 4. Lazy plugin loading

Currently, all language packages are imported at startup (via the
plugin modules). For workspaces with many languages, this is wasteful.
Make plugin loading lazy:

- The `LanguagePlugin.package` attribute tells the loader what to
  import.
- The actual `tree_sitter_*` package is imported only when the plugin
  is first used (when `ts_adapter.py` needs to create a parser).
- If the package is not installed, the tool returns a clear error:
  "Language support for .rs requires tree-sitter-rust. Install it
  with: pip install tree-sitter-rust"

This is already partially handled by `ts_adapter.py`'s
`_language_for_spec` which does `importlib.import_module(spec.package)`.
Verify this works lazily (the import happens on first use, not at
plugin registration time).

### 5. Update error messages

When a tool encounters a file with an unregistered extension in a
workspace, the error message should:

- List the extensions available in THIS workspace (not all globally
  registered extensions)
- Suggest how to enable the missing language (e.g. "Add .rs to
  codeToolsWorkspaceLanguages in settings, or install
  tree-sitter-rust")

### 6. Tests

- Test that `WorkspaceLanguageRegistry` respects a restricted
  extension list.
- Test that a tool called with a workspace that doesn't support the
  file's language returns a clear error.
- Test that workspace-wide searches only iterate extensions available
  in the workspace.
- Test that lazy loading works (plugin package is not imported until
  first use).
- Test that the default workspace registry includes Python and JS.

## Constraints

- This goal depends on goals 59 and 60 being complete.
- Do not change the model-facing API (same tool names, same
  parameters).
- Do not add entries to the file-size allowlist.
- No new Python file may exceed 500 lines (AGENTS.md).
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.