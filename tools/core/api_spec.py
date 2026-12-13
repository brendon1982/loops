"""Derivation of the API-bound tool schema from an internal tool spec.

The internal ``TOOL_SPEC`` dicts carry keys the model must never see
(``short_description``, ``nudge_section``, ...). This module derives
the API payload's tool entry by keeping only ``type`` and ``function``,
so the internal specs stay the single source of truth without leaking
internal details into the API tool schema.

The helper is deliberately tolerant: a dict that is not an internal
spec (no ``function`` key) is passed through unchanged, so callers can
hand-build plain tool dicts without going through a registry.
"""

from __future__ import annotations

#: The internal-only top-level keys stripped from a spec before it
#: reaches the API. Kept for documentation and for the guard tests.
INTERNAL_SPEC_KEYS = ("short_description", "nudge_section")


def api_spec(spec: dict) -> dict:
    """Derive the API-bound tool schema from an internal spec.

    Strips internal-only keys (``short_description``, ``nudge_section``,
    ...) so only ``type`` and ``function`` reach the model. Dicts that
    are not internal specs (no ``function`` key) are returned unchanged.
    """
    if not isinstance(spec, dict) or "function" not in spec:
        return spec
    return {"type": spec["type"], "function": spec["function"]}


def api_specs(specs) -> list:
    """Derive the API-bound tool list from a list of internal specs."""
    return [api_spec(spec) for spec in specs]


__all__ = ["INTERNAL_SPEC_KEYS", "api_spec", "api_specs"]
