"""Parser/tree cache keyed by file path.

A cached tree is reused only while the file's mtime and size are
unchanged; otherwise the entry is dropped and the file is re-parsed.
``invalidate(path)`` drops an entry explicitly (e.g. after a write).

Note: node handles are always resolved against a freshly-read file via
``ts_adapter.resolve_handle``; this cache is for tools that only need
the tree structure, never for caching ranges across calls.
"""

import threading
from pathlib import Path

from tools.code.ts_adapter import (
    MissingLanguagePackageError,
    parse_file,
)

#: path -> (mtime_ns, size, tree)
_CACHE = {}
_LOCK = threading.Lock()


def _stat_key(path):
    st = Path(path).stat()
    return st.st_mtime_ns, st.st_size


def get_tree(path, spec=None):
    """Return the parsed tree for ``path``, reusing the cache when valid.

    The cache entry is invalidated automatically when the file's mtime
    or size changes. ``spec`` (the ``LanguagePlugin`` for the file)
    is optional; when given, the tree is parsed with that plugin's
    language instead of the global registry lookup.

    Returns:
        tree_sitter.Tree

    Raises:
        MissingLanguagePackageError: if the plugin's ``tree_sitter_*``
            package is not installed (lazy import, goal 61).
    """
    path = Path(path)
    key = _stat_key(path)
    with _LOCK:
        entry = _CACHE.get(path)
        if entry is not None and entry[:2] == key:
            return entry[2]
    if spec is not None:
        tree = parse_file(path, spec)
    else:
        tree = parse_file(path)
    with _LOCK:
        _CACHE[path] = (key[0], key[1], tree)
    return tree


def invalidate(path):
    """Drop the cache entry for ``path`` (no-op if not cached)."""
    path = Path(path)
    with _LOCK:
        _CACHE.pop(path, None)
