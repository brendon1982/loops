#!/usr/bin/env python3
"""Read-only HTTP endpoints exposing the full prompt inventory.

Serves the two GET endpoints the inventory screen consumes:

* ``GET /api/prompts`` — the catalog: one entry per prompt kind
  (chat turn, loop iteration, subagent run, classifier/title,
  ask-agent message) with its section structure (name, provenance,
  condition, char count, preview) plus per-kind base-resolution
  cascade info (loop layers, chat setting-vs-default, stale flags).
* ``GET /api/prompts/<kind>?variant=current|default`` — the
  on-demand full renders (see :mod:`ralphman.prompts_render`):
  ``current`` resolves live settings and dynamic inputs exactly as
  production does; ``default`` renders the same builders with the
  built-in defaults.

Design constraints:

* Every render calls the REAL section-capturing builders (the chat
  engine's ``compose_system_prompt``, the loop engine's
  ``build_system_prompt``, ``build_subagent_prompt``, the classifier's
  message builder) through their section-capture recipes — the
  endpoint never re-implements assembly.
* Read-only: settings are loaded, never saved; nothing is written
  anywhere (the progress record is read through its store's read
  path, which opens the database read-only).
"""

from __future__ import annotations

import logging

logger = logging.getLogger("ralphman.prompts_api")

#: The prompt kinds the catalog serves, in display order.
KINDS = ("chat", "loop", "subagent", "classifier", "ask_agent")

#: The preview snippet length (the catalog stays light: previews
#: only; full text comes from the per-kind endpoint).
PREVIEW_CHARS = 160


def handle_prompts_get(handler, path: str, parsed) -> None:
    """Route ``/api/prompts`` and ``/api/prompts/<kind>``."""
    if path == "/api/prompts":
        return handler._send_json(catalog())
    prefix = "/api/prompts/"
    if path.startswith(prefix):
        kind = path[len(prefix):].strip("/")
        if kind not in KINDS:
            return handler._send_error_json(
                "Unknown prompt kind: %s" % kind, 404)
        variant = _variant_param(parsed.query)
        if variant is None:
            return handler._send_error_json(
                "variant must be 'current' or 'default'.", 400)
        try:
            from ralphman.prompts_render import render_kind
            return handler._send_json(render_kind(kind, variant))
        except Exception as exc:  # noqa: BLE001 - report, never crash
            logger.warning("prompt render failed for %r: %s", kind, exc,
                           exc_info=True)
            return handler._send_error_json(
                "Prompt render failed: %s" % exc, 500)
    return handler._send_error_json("Not found", 404)


def _variant_param(query: str):
    """The ``variant`` query param; ``"current"`` when absent.

    Returns ``None`` for a present-but-invalid value so the handler
    can answer 400.
    """
    variant = "current"
    for part in (query or "").split("&"):
        name, _, value = part.partition("=")
        if name == "variant":
            if value in ("current", "default"):
                variant = value
            else:
                return None
    return variant


def catalog() -> dict:
    """The inventory catalog: one light entry per prompt kind."""
    settings = _load_settings()
    return {
        "kinds": {
            kind: _catalog_entry(kind, settings) for kind in KINDS
        },
    }


def _load_settings() -> dict:
    """The live settings dict (defaults merged in), for previews.

    A corrupt settings file must not take the catalog down: the
    built-in defaults are the honest fallback, and the failure is
    logged.
    """
    try:
        import paths
        return paths.get_settings_store().load()
    except Exception:  # noqa: BLE001
        logger.debug("settings load failed; catalog uses defaults",
                     exc_info=True)
        from ralphman.settings.defaults import default_settings
        return default_settings()


def _catalog_entry(kind: str, settings: dict) -> dict:
    """One catalog entry: sections, cascade info, total size."""
    from ralphman.prompts_render import kind_sections
    sections = kind_sections(kind, settings)
    rendered = sum(len(section["text"]) for section in sections)
    joined = sum(len(section["text"]) + 2 for section in sections) - 2
    if joined < 0:
        joined = 0
    return {
        "sections": [_section_view(section) for section in sections],
        "cascade": _cascade_view(kind, settings),
        "total_chars": rendered,
        "joined_chars": joined,
    }


def _section_view(section: dict) -> dict:
    """The light per-section view: metadata plus a preview snippet."""
    text = section["text"]
    preview = text[:PREVIEW_CHARS]
    if len(text) > PREVIEW_CHARS:
        preview += "..."
    return {
        "name": section["name"],
        "provenance": section["provenance"],
        "condition": section["condition"],
        "chars": len(text),
        "preview": preview,
    }


def _cascade_view(kind: str, settings: dict) -> dict:
    """The kind's base-resolution cascade info.

    Loop: the instruction cascade layers (the former board-DB shadow
    layer was dropped — surfaced as ``dropped`` so the screen can show
    the full history), the configured value's presence, which layer
    wins, and whether the configured text matches a known-stale
    generation. Chat: whether the base comes from the setting or the
    built-in default. Other kinds carry no base cascade.
    """
    if kind == "loop":
        from shared.prompts import DEFAULT_PROMPT
        try:
            from settings.stale_prompts import STALE_LOOP_PROMPTS
        except ImportError:
            from stale_prompts import STALE_LOOP_PROMPTS
        configured = str(settings.get("loopPrompt") or "").strip()
        # The setting's built-in default IS DEFAULT_PROMPT, so a value
        # equal to it resolves exactly as the default layer would —
        # report "default" as the winning layer.
        wins_setting = bool(configured) and configured != DEFAULT_PROMPT.strip()
        # Compare against the stripped stale generations: the settings
        # store strips the stored value, the constants carry trailing
        # newlines.
        stale = configured in {text.strip() for text in STALE_LOOP_PROMPTS}
        return {
            "layers": [
                {"name": "board_db",
                 "source": "board database loop_config.prompt",
                 "present": False, "dropped": True,
                 "note": "the shadow layer was dropped; the setting "
                         "is the single source of truth"},
                {"name": "setting",
                 "source": "loopPrompt setting",
                 "present": wins_setting,
                 "chars": len(configured)},
                {"name": "default",
                 "source": "shared.prompts.DEFAULT_PROMPT",
                 "chars": len(DEFAULT_PROMPT)},
            ],
            "winning": "setting" if wins_setting else "default",
            "stale": stale,
        }
    if kind == "chat":
        # The built-in default ships inside the defaults dict itself, so
        # "configured" means the setting differs from the built-in text
        # — not merely that it is non-empty (the builder falls back to
        # CHAT_SYSTEM_PROMPT only on a blank setting).
        from ralphman.chat_engine.prompt_constants import CHAT_SYSTEM_PROMPT
        configured = str(settings.get("chatSystemPrompt") or "").strip()
        differs = bool(configured) and configured != CHAT_SYSTEM_PROMPT.strip()
        return {
            "source": "setting" if differs else "default",
            "configured": bool(differs),
            "chars": len(configured),
            # The chat base has no recorded stale generations.
            "stale": False,
        }
    return {"source": "builder"}
