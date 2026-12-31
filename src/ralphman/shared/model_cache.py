"""Shared model-cache wrapper for the API clients.

Every API client (``shared.api_client``, ``shared.anthropic_client``,
``shared.responses_client``) resolves an empty configured model by
querying the endpoint's models list, and caches the result per
normalised ``base_url`` so the loop's per-iteration ``chat`` call
does not pay an extra round-trip each time. The cached-resolve /
clear semantics are identical across the three clients; they live
here once. Each client owns its OWN cache (its own dict and lock) and
passes its own ``resolve_model`` in, so one client's
``clear_model_cache`` never touches another's entries.

Thread-safety contract: the lock is held across the resolve
round-trip so concurrent callers share one request instead of
stampeding the endpoint.
"""

from __future__ import annotations

import threading


class ModelCache:
    """Per-endpoint cache of resolved models, backed by a resolve fn.

    ``cache`` maps a normalised ``base_url`` to the resolved model id;
    ``lock`` guards it; ``resolve_fn(base_url, api_key, clock=...)``
    performs the actual endpoint query (the client's ``resolve_model``)
    and is called while the lock is held.
    """

    def __init__(self, cache: dict, lock: threading.Lock, resolve_fn):
        self._cache = cache
        self._lock = lock
        self._resolve_fn = resolve_fn

    def clear(self) -> None:
        """Drop every cached resolved model (e.g. after a settings change)."""
        with self._lock:
            self._cache.clear()

    def resolve(self, base_url: str, api_key: str,
                clock=None) -> str:
        """Return the cached model for ``base_url``, resolving once.

        Thread-safe: the lock is held across the resolve round-trip so
        concurrent callers share one request instead of stampeding the
        endpoint.
        """
        key = base_url.rstrip("/")
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                return cached
            model = self._resolve_fn(base_url, api_key, "", clock=clock)
            self._cache[key] = model
            return model
