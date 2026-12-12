# Goal 73: Tree-sitter shell intent parsing — bash and PowerShell

Replace the text-based shell command parsing in `tools/intent/shell.py`
with Tree-sitter-based parsing for posix (bash) and powershell shells.
The intent parser produces semantic keys from the CST instead of
regex/shlex heuristics.

## Context

The current `tools/intent/shell.py` (331 lines) uses `shlex.split()`,
regex chain splitting, and manual quote tracking to parse shell
commands into `<kind>:<target>` signatures. This has real limitations:

- Pipelines are keyed on the first command only (false positives when
  the model varies downstream commands)
- No understanding of subshells, heredocs, process substitution
- Quote tracking is manual and fragile
- No structural understanding of compound commands

Tree-sitter grammars (`tree-sitter-bash`, `tree-sitter-powershell`)
give us proper CSTs for both shell types.

## Design decisions (from the brainstorming session)

1. **Use `shell_kind` to pick the grammar**: `"posix"` → bash grammar,
   `"powershell"` → PowerShell grammar, `"cmd"` → keep the current
   text-based parser (no good Tree-sitter grammar for interactive
   cmd.exe).

2. **Pipeline keying**: key on ALL pipeline segments, not just the
   first command. `cat foo | grep hello` and `cat foo | grep world`
   are different intents. Same pipeline repeated = same key = ladder
   fires.

3. **Error handling**: if the Tree-sitter parse produces ERROR nodes,
   fall back to a simple prefix-based key (first few words of the
   command). Do NOT fall back to the full text-based parser for
   posix/powershell — the command will likely fail at execution
   anyway, so key accuracy doesn't matter much.

4. **cmd.exe**: always use the current text-based parser. No
   Tree-sitter attempt.

5. **Reuse the plugin architecture**: the shell parser should use
   `tools/code/ts_adapter.py` for parsing (the shared Tree-sitter
   foundation). It does NOT need the full `LanguagePlugin` protocol
   (shell isn't a code language), but it should use the same parsing
   infrastructure.

## What to do

### 1. Thread `shell_kind` into the intent system

Currently `command_key(name, arguments)` in `shared/duplicates.py`
doesn't receive `shell_kind`. The loop state has it (`state.shell_kind`)
but it's not passed to the intent system.

Update the call chain:

- `ralphman/loop/steps.py` line 223: `key = command_key(name, arguments)`
  → `key = command_key(name, arguments, shell_kind=state.shell_kind)`
- `shared/duplicates.py::command_key()`: add `shell_kind` parameter,
  pass it through to `operation_key()`
- `tools/intent/signature.py::operation_key()`: add `shell_kind`
  parameter, pass it to `shell_intent()`
- `tools/intent/shell.py::shell_intent()`: add `shell_kind` parameter

Also update the chat engine's duplicate detection
(`ralphman/chat_engine/turn.py`) if it calls `command_key` — check
whether it has access to `shell_kind` or needs a default.

### 2. Create `tools/intent/shell_parser.py`

A new module that handles Tree-sitter-based shell parsing:

```python
"""Tree-sitter shell command parsing for intent signatures."""

def parse_shell_command(command: str, shell_kind: str):
    """Parse a shell command into a CST.
    
    Returns (tree, root_node) for posix/powershell, or None for cmd
    (caller falls back to text parser).
    """
    if shell_kind == "posix":
        return _parse_with_grammar(command, "tree_sitter_bash")
    if shell_kind == "powershell":
        return _parse_with_grammar(command, "tree_sitter_powershell")
    return None  # cmd.exe: caller uses text parser
```

Use `tools/code/ts_adapter.py`'s parsing functions where possible.
If the adapter doesn't support arbitrary source parsing (it may be
file-focused), add a `parse_source(command, language)` helper or
use the adapter's underlying parser directly.

### 3. Rewrite `shell_intent()` in `tools/intent/shell.py`

The new `shell_intent(command, shell_kind)`:

1. If `shell_kind == "cmd"`: use the existing text-based parser
   (keep `_split_chain`, `_classify_shell`, etc. — they stay for cmd)
2. If `shell_kind` is `"posix"` or `"powershell"`:
   a. Parse with Tree-sitter via `shell_parser.py`
   b. If parse succeeds (no ERROR nodes): walk the CST to extract
      the semantic key
   c. If parse produces ERROR nodes: return a simple prefix-based
      key (first 3 words, normalised)
3. Walk the CST to find:
   - Command nodes (the actual commands being run)
   - Pipeline nodes (split into segments — key on ALL segments)
   - Chain nodes (`&&`, `||`, `;` — split into segments)
   - File arguments (the primary target of each command)
   - Redirections (output targets)
4. Classify each command segment into (kind, target) using the
   existing classification logic (`_classify_shell` can be reused
   for the classification part — it takes tokens, not raw text)
5. Join segment signatures with `+` (sorted, so order doesn't matter)

### 4. CST walking strategy for bash

The bash grammar produces these relevant node types:
- `program` — top level
- `command` — a simple command (name + arguments)
- `declaration_command` — variable assignment
- `pipeline` — commands connected by `|`
- `compound_statement` — `if`, `for`, `while`, etc.
- `command_substitution` — `$(...)` or backticks
- `redirected_statement` — command with redirection
- `file_redirect` / `heredoc_redirect` / `heredoc_body` — redirections
- `binary_expression` — `&&` / `||` chains (verify exact node type)
- `variable_name` / `variable_value` — variable assignments
- `word` — arguments and file names
- `comment` — comments

For intent extraction:
- Walk the tree to find all `command` nodes at the top level (not
  inside subshells or compound statements — those are nested)
- For `pipeline` nodes, extract each command in the pipeline
- For `&&`/`||` chains, extract each side
- For each command, extract the command name and the first file-like
  argument (reuse `_looks_like_path` logic or walk `word` nodes)
- For redirections, extract the target file

### 5. CST walking strategy for PowerShell

The PowerShell grammar produces:
- `program` / `statement_list` — top level
- `command_name` — the command being invoked
- `pipeline` — commands connected by `|`
- `command` — a full command with arguments
- `argument` / `string` / `variable` — arguments
- `redirection` — output redirection
- `if_statement`, `foreach_statement`, `while_statement` — compound

Similar walking strategy: find commands, split pipelines, extract
targets.

### 6. Keep the text-based parser for cmd.exe

The existing `_split_chain`, `_classify_shell`, `_segment_intent`,
`_first_path`, `_looks_like_path`, `_redirect_target`, and
`_normalise_prefix` functions stay in `shell.py` for cmd.exe use.
They are NOT removed — they're the cmd.exe fallback.

However, simplify where possible: the `_split_chain` function's
manual quote tracking is only needed for cmd.exe now (bash/PowerShell
use Tree-sitter). Consider whether the quote tracking can be
simplified for cmd.exe's simpler quoting rules.

### 7. Update `tools/intent/signature.py`

The `intent_signature()` function calls `shell_intent(command)`.
Update it to pass `shell_kind`:

```python
if name == "run_command":
    command = str(arguments.get("command", "")).strip()
    return shell_intent(command, shell_kind=shell_kind)
```

The `operation_key()` function also needs the `shell_kind` parameter
threaded through.

### 8. Update `shared/duplicates.py`

`command_key()` needs the `shell_kind` parameter:

```python
def command_key(name: str, arguments: dict, shell_kind: str = "posix") -> str | None:
    return operation_key(name, arguments, shell_kind=shell_kind)
```

Default to `"posix"` for callers that don't have shell context (e.g.
the chat engine, if it doesn't track shell kind).

### 9. Update callers

- `ralphman/loop/steps.py`: pass `shell_kind=state.shell_kind`
- `ralphman/chat_engine/turn.py`: check if it calls `command_key` and
  whether it has shell context. If not, use the default.
- Any other callers of `command_key` or `operation_key`.

### 10. Tests

- Test that `shell_intent("cat foo.txt | grep hello", "posix")`
  produces a key that includes BOTH `cat foo.txt` and `grep hello`
  (not just the first command).
- Test that `shell_intent("cat foo.txt | grep hello", "posix")` and
  `shell_intent("cat foo.txt | grep world", "posix")` produce
  DIFFERENT keys.
- Test that `shell_intent("cat foo.txt | grep hello", "posix")`
  repeated produces the SAME key (ladder should fire).
- Test that `shell_intent("dir /b && echo hello", "cmd")` uses the
  text-based parser and produces the same key as before.
- Test that `shell_intent("Get-ChildItem *.txt | Select-String hello", "powershell")`
  produces a key that includes both segments.
- Test that an unparseable command (ERROR nodes) produces a
  prefix-based key, not a crash.
- Test that `command_key` with `shell_kind="powershell"` works.
- Test that the existing duplicate ladder behavior is preserved for
  cmd.exe commands.
- Test that chained commands (`&&`, `||`, `;`) still produce sorted
  composite keys.

## Constraints

- The model-facing API does not change (same tool names, same
  parameters).
- The duplicate ladder logic (`evaluate_call`) does not change — only
  the key generation changes.
- Do not remove the text-based parser — it's still needed for cmd.exe.
- Do not add entries to the file-size allowlist.
- No new Python file may exceed 500 lines (AGENTS.md). If
  `shell_parser.py` + the rewritten `shell.py` together would exceed
  500 lines, split the CST walking logic into a separate module.
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.