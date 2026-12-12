# Goal 55: Per-language query sets for `code_find_node`

The `code_find_node` tool currently has four curated query kinds
(`long_function`, `bare_except`, `class_inheriting`, `todo_comment`)
with Python-specific Tree-sitter S-expression queries. This goal
refactors the query system to support per-language query sets while
keeping the same kind names visible to the model (option 2 from the
design discussion: unified kinds, language-specific S-expressions).

## Design

The model calls `code_find_node(kind="long_function", path="...")` and
gets results regardless of whether the file is Python or JavaScript.
The tool internally selects the correct S-expression query based on
the file's language.

### Query structure change

In `tools/code/ts_queries.py`, change `QUERIES` from a flat
`{kind: query_string}` dict to a nested
`{kind: {extension: query_string}}` dict:

```python
QUERIES = {
    "long_function": {
        ".py": "(function_definition name: (identifier) @name body: (block) @body)",
        ".js": "(function_declaration name: (identifier) @name body: (statement_block) @body)",
    },
    "bare_except": {
        ".py": "(except_clause) @exc",
        ".js": "(catch_clause) @exc",
    },
    "class_inheriting": {
        ".py": "(class_definition name: (identifier) @name superclasses: (argument_list (identifier) @base))",
        ".js": "(class_declaration name: (identifier) @name (class_heritage (extends_clause (identifier) @base)))",
    },
    "todo_comment": {
        ".py": "(comment) @comment",
        ".js": "(comment) @comment",
    },
}
```

**Important**: The JS S-expressions above are starting points. You must
verify each one against the actual tree-sitter-javascript 0.25.0 grammar
by parsing test code and checking that the query matches. The node types
and field names may differ from what's shown here. Specifically:

- `long_function` in JS: `function_declaration` has a `statement_block`
  body (not `block`). Also consider whether `arrow_function` should be
  included (it has an `expression_body` or `statement_block`).
- `bare_except` in JS: `catch_clause` — verify the field name for the
  capture node.
- `class_inheriting` in JS: `class_declaration` with `class_heritage`
  containing an `extends_clause`. Verify the exact nesting.
- `todo_comment`: `comment` node type is the same in JS.

### Tool dispatch change

In `tools/code_find_node.py`:

- The tool currently uses a single query per kind. Change it to look up
  the query by `(kind, file_extension)`.
- For workspace-wide searches, the tool already iterates files (after
  goal 54's fix). For each file, use the query matching that file's
  extension.
- If a kind has no query for a file's extension, skip that file
  silently (don't error — the model shouldn't need to know which
  languages support which kinds).
- The `KINDS` tuple stays the same (the model sees the same kind names
  regardless of language).

### Post-processing changes

Some kinds have Python-specific post-processing logic in
`code_find_node.py`:

- `bare_except`: the caller checks whether the except clause has no
  exception type (Python) or no catch parameter (JS). Verify the JS
  `catch_clause` grammar — in JS, `catch { }` (no parameter) is valid
  ES2019+. The "bare" check should look for the absence of a parameter
  node.
- `class_inheriting`: the caller filters by base name. The JS query
  captures `@base` from the extends clause — verify this works.
- `long_function`: the caller filters by body length. The JS body node
  is `statement_block` (not `block`) — the line-counting logic should
  work the same since it uses byte ranges.

### Update `valid_kinds_text()`

The error message helper should still list the same kind names. No
change needed unless you want to add language info to the error (not
required).

## Tests

- Test that `code_find_node(kind="long_function")` finds functions in
  both `.py` and `.js` files.
- Test that `code_find_node(kind="bare_except")` finds bare excepts in
  `.py` and bare catches in `.js`.
- Test that `code_find_node(kind="class_inheriting")` finds classes
  with inheritance in both languages.
- Test that `code_find_node(kind="todo_comment")` finds TODO/FIXME
  comments in both languages.
- Test that a kind with no query for a given extension is skipped
  gracefully (e.g. if you add a Python-only kind later).
- Use the fixture files from goal 54 (`sample.js`, `queries_sample.js`)
  plus any additional fixtures needed.

## Constraints

- The model-facing API does not change: same tool name, same kind
  names, same parameters. The model never specifies a language.
- Do not add raw query passthrough (still curated-only).
- This goal is additive: existing Python query behavior must not
  change. All existing tests must pass.
- Do not add entries to the file-size allowlist.
- No new Python file may exceed 500 lines (AGENTS.md).
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.