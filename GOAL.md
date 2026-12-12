# Goal 54: Enable JavaScript in the code-tools foundation

The code tools (`code_outline`, `code_symbol_at`, `code_find_def`,
`code_find_node`, `code_edit_node`, `code_wrap_node`) currently only
support `.py` files. This goal adds JavaScript (`.js`) support to the
foundation layer and fixes hardcoded Python assumptions in the tool
modules so that all tools work on `.js` files.

## What to do

### 1. Add `tree-sitter-javascript` to requirements

- Add `tree-sitter-javascript==0.25.0` to `requirements.txt` (pinned,
  same style as the existing `tree-sitter-python==0.25.0` entry).
- Verify it installs and imports cleanly:
  `python -c "import tree_sitter_javascript; print('ok')"`.

### 2. Register `.js` in the language registry

In `tools/code/ts_languages.py`, add a `.js` entry to the `LANGUAGES`
dict:

```python
".js": LanguageSpec(
    extension=".js",
    package="tree_sitter_javascript",
    language_fn="language",
    definition_types=(
        "function_declaration",
        "class_declaration",
        "method_definition",
        "arrow_function",
    ),
),
```

These are the Tree-sitter JS node types that represent definitions
(verified against tree-sitter-javascript 0.25.0). Note: JS has no
`decorated_definition` equivalent — decorators don't exist in JS.

### 3. Fix hardcoded `.py` file iteration in `code_find_def` and `code_find_node`

Both `tools/code_find_def.py` and `tools/code_find_node.py` have a
`_iter_python_files(root)` function that uses `rglob("*.py")`. This
must become language-aware:

- Replace `_iter_python_files` with a function that iterates all
  registered extensions from `LANGUAGES` (e.g. `rglob` for each
  extension in `LANGUAGES.keys()`).
- The function should still respect the existing exclusion list
  (`.git`, `__pycache__`, `node_modules`, `.ralph` — same as
  `searchSkipDirs` in settings).
- Both tools currently hardcode `language_for_path(Path("x.py"))` to
  get `definition_types` for workspace-wide searches. This must change:
  when searching a workspace, the tool should use the definition types
  appropriate to each file's language, or iterate per-language. The
  simplest correct approach: for workspace-wide searches, group files
  by extension and use the corresponding `LanguageSpec.definition_types`
  for each group.

### 4. Fix `Path("x.py")` dummy in `code_edit_node`

In `tools/code_edit_node.py`, the helper functions `_all_handles` and
`_resolve` use `language_for_path(Path("x.py"))` as a dummy to get
`definition_types`. This is a latent bug — it works only because the
only registered language is Python. Change these helpers to accept
`definition_types` as a parameter (or the `LanguageSpec` directly) so
they work for any language. The caller already has the correct spec
from `language_for_path(target)`.

### 5. Update `code_wrap_node`'s Python-specific validation gate

In `tools/code_wrap_node.py`, the `ast.parse` validation is already
gated on `target.suffix.lower() == ".py"`. This is correct — JS files
don't need stdlib AST validation (Tree-sitter's JS parser is strict
enough). No change needed here, but verify the gate works correctly
for `.js` files (i.e. the `ast.parse` block is skipped).

### 6. Add JS fixture files

Create `tests/fixtures/code_tools/sample.js` with a structure that
mirrors `sample.py`:

```javascript
/** Sample JavaScript file for the code-tools tests. */

class SchedulerService {
    /** Schedules things. */
    run(job) {
        return job.execute();
    }

    _cleanup() {
        // Private helper.
    }
}

function helper(x) {
    return x + 1;
}

const decorated = () => {
    return null;
};

const MESSAGE = "héllo — wörld ✓ 日本語";
```

Also create `tests/fixtures/code_tools/queries_sample.js` for the
find_node query tests (goal 55 will use this — create it here so the
fixture exists, but the query tests themselves are goal 55's scope).

### 7. Add tests

- Test that `language_for_path("foo.js")` returns the JS spec.
- Test that `code_outline` works on `sample.js` (returns the expected
  definitions).
- Test that `code_symbol_at` works on `sample.js`.
- Test that `code_find_def` finds a symbol in a `.js` file.
- Test that `code_edit_node` can resolve a handle in a `.js` file.
- Test that workspace-wide `code_find_def` / `code_find_node` iterate
  both `.py` and `.js` files.

## Constraints

- This goal is additive: do not change the behavior of existing Python
  file handling. All existing Python tests must pass unchanged.
- Do not add entries to the file-size allowlist.
- No new Python file may exceed 500 lines (AGENTS.md).
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.