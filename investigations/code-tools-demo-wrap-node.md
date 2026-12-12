# Demo: `code_wrap_node` structural wrapping transforms (goal 39)

Scratch demo: `tools/code_symbol_at.py` copied to a temp workspace;
each transform applied to the `code_symbol_at` function. The result
parses cleanly (`ast.parse` verified).

## 1. `try_except` on a function

Call:

```python
code_wrap_node("code_symbol_at.py", "function", "code_symbol_at",
               "try_except")
```

Result: `Wrapped 'code_symbol_at' body in try/except(Exception): was
lines 146-227, now 146-230.`

### Before (lines 146-152)

```python
def code_symbol_at(
    path: str,
    line: int,
    workspace: Path,
) -> str:
    """Report the definitions enclosing ``line`` in ``path``.

```

### After (lines 146-152)

```python
@cache
def code_symbol_at(
    path: str,
    line: int,
    workspace: Path,
) -> str:
    try:
```

### After (handler tail, lines 226-230)

```python
                kind = "method"
            start, end = node_range(node)
            lines.append(f"{'  ' * (depth + 1)}{kind} {qual} ({start}-{end})")
        return "\n".join(lines)
    except Exception:
```

The body is re-indented one level; the handler body is `raise`
(re-raise), so the wrap is behavior-preserving.

## 2. `decorator` on the same function

Call:

```python
code_wrap_node("code_symbol_at.py", "function", "code_symbol_at",
               "decorator", decorator="@cache")
```

Result: `Added decorator '@cache' to 'code_symbol_at' (was lines
146-230, now 147-231).`

### After (lines 146-148)

```python
@cache
def code_symbol_at(
    path: str,
```

## Notes

- Both transforms validated the transformed source with tree-sitter
  AND `ast.parse` (tree-sitter's Python grammar is
  indentation-lenient) before writing; a broken file is never
  written.
- The tool is not registered in any registry yet.
