# Demo: `code_symbol_at` against `ralphman/scheduler.py`

Ran the new tool (goal 35) against real lines from
`ralphman/scheduler.py` — one module-level line, one class-header line,
and two lines inside methods (including a nested local function).

```text
$ python -c "from pathlib import Path; from tools.code_symbol_at import code_symbol_at; [print(code_symbol_at('ralphman/scheduler.py', n, Path('.'))) for n in (1, 77, 125, 186, 265)]"
```

## Line 1 — module level (shebang)

```text
line 1 is module-level code (not inside any definition)
```

## Line 77 — class header

```text
line 77 is inside:
  class Scheduler (77-354)
```

## Line 125 — inside `Scheduler.start`

```text
line 125 is inside:
  class Scheduler (77-354)
    method Scheduler::start (123-131)
```

## Line 186 — inside `Scheduler._run`

```text
line 186 is inside:
  class Scheduler (77-354)
    method Scheduler::_run (184-192)
```

## Line 265 — class header of `Scheduler` (nested function on 266)

Line 265 is the `def target():` header inside `_run_in_worker`; the
descendant at column 0 of that line is the enclosing method, so the
chain stops there. Line 266 (inside the nested function's body) shows
the full nesting, with the local function labeled `method` because it
has an enclosing class in its qualified-name chain:

```text
line 265 is inside:
  class Scheduler (77-354)
    method Scheduler::_run_in_worker (255-280)
```

```text
line 266 is inside:
  class Scheduler (77-354)
    method Scheduler::_run_in_worker (255-280)
      method Scheduler::_run_in_worker::target (265-269)
```

## Notes

- Language auto-detected from the `.py` extension; no language
  parameter needed.
- The chain is indented by nesting depth, so a stack-trace line maps
  straight to class > method > function context.
- Out-of-range lines produce the actionable error:
  `line 9999 is beyond the end of the file (364 lines). Use code_outline
  to see the file's structure.`
