# Demo: `code_edit_node` on a real repo file

Scratch copy of `tools/code_search_def.py` (226 lines before, 211 after).
Reverted afterwards: True.

## 1. Dry-run preview (no write)

```
[dry-run] Replaced '_search_file' (was lines 103-122, 20 lines) with 3 lines. File now has 211 lines. The file was NOT modified.
```

## 2. Real edit

Replaced the whole `_search_file` function (a 3-line stub) via its
handle `function::_search_file`:

```
Replaced '_search_file' (was lines 103-122, 20 lines) with 3 lines. File now has 211 lines.
```

## 3. Before (excerpt)

```python
    "vendor",
    "vendored",
    "third_party",
}


def _iter_python_files(root: Path):
    """Yield every ``.py`` file under ``root``, skipping excluded dirs."""
```

## 4. After (excerpt)

```python
    "vendor",
    "vendored",
    "third_party",
}
```

## Notes

* The handle resolved against a freshly-read file; the replacement
  included the `def` line, as required.
* The spliced source was re-parsed before writing; a broken
  replacement would have been rejected with line numbers.
* The parser cache for the path was invalidated after the write.
