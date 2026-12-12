# Goal 56: JavaScript support for `code_wrap_node` + prompt updates

This goal adds JavaScript-appropriate transforms to `code_wrap_node`
and updates the prompt guidance to mention JavaScript support. It
depends on goals 54 and 55 being complete.

## What to do

### 1. Add JS-appropriate wrap transforms

The current `code_wrap_node` supports two transforms:
- `try_except`: wraps a function body in `try: / except Exception:`
- `decorator`: adds a `@decorator` line above a `def`

For JavaScript:
- `try_except` → should emit `try { ... } catch (e) { ... }` syntax
  for `.js` files. The transform logic should detect the file language
  and emit the correct syntax.
- `decorator` → JavaScript has no decorators. For `.js` files, this
  transform should return a clear error: "Decorators are not supported
  in JavaScript. Use code_edit_node to add wrapper logic manually."

Implementation approach:
- In `_wrap_try_except`, check the file extension (or the
  `LanguageSpec`) and emit Python or JS syntax accordingly.
- In `_wrap_decorator`, check the file extension and return the error
  message for non-Python files.
- The `except_clause` parameter for `try_except` in JS should map to
  the catch parameter name (default: `e`). The error message should
  explain this mapping.

### 2. Update the tool description

In `tools/code_wrap_node.py`, update the `TOOL_SPEC` description to
mention that:
- `try_except` works for both Python and JavaScript (emits the
  correct syntax per language).
- `decorator` is Python-only.

### 3. Update prompt guidance

Update both prompt files to mention JavaScript support:

**`shared/prompts.py`** (board DB / v2 loop prompt):
- Change "list the functions/classes in a Python file" to "list the
  functions/classes in a Python or JavaScript file" (or similar).
- Update the Tree-sitter guidance paragraph to mention that the code
  tools support Python and JavaScript files.

**`ralphman/settings/defaults.py`** (`loopPrompt` default):
- Same changes as above, keeping the two prompts in sync.

**Note**: The user's `settings.json` may have an older prompt persisted.
Do NOT modify `settings.json` — only update the code defaults. The user
can update their settings through the UI if needed.

### 4. Add JS fixture files for wrap_node

Create `tests/fixtures/code_tools/wrap_sample.js`:

```javascript
/** Sample JavaScript file for code_wrap_node tests. */

function unprotected() {
    return riskyOperation();
}

class Service {
    handle(request) {
        return process(request);
    }
}

const safe = () => {
    return doWork();
};
```

### 5. Add tests

- Test that `code_wrap_node(transform="try_except")` on a `.js` file
  produces valid `try { ... } catch (e) { ... }` syntax.
- Test that `code_wrap_node(transform="try_except", except_clause="Error")`
  on a `.js` file produces `catch (Error) { ... }` (or whatever the
  correct JS syntax is — verify).
- Test that `code_wrap_node(transform="decorator")` on a `.js` file
  returns a clear error message.
- Test that the transformed JS source parses cleanly (no Tree-sitter
  errors).
- Test that existing Python wrap_node tests still pass unchanged.

## Constraints

- This goal depends on goals 54 and 55. If those are not complete,
  report BLOCKED and do not proceed.
- Do not change the behavior of existing Python wrap_node transforms.
- Do not add entries to the file-size allowlist.
- No new Python file may exceed 500 lines (AGENTS.md).
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.