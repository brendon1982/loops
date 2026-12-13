#!/usr/bin/env python3
"""Settings package for RalphMan (split from the former ``settings.py``).

The public API is unchanged from the old single module; this ``__init__``
re-exports everything callers import:

* :mod:`ralphman.settings.defaults` — ``DEFAULTS``, ``DATA_DIR``,
  ``SETTINGS_FILE``, ``instance_suffix``, ``settings_path``,
  ``LOOP_PROMPT_MAX``, ``LEGACY_LOOP_PROMPT``, ``default_settings``.
* :mod:`ralphman.settings.validation` — ``validate_settings``,
  ``validate_review_pipeline``, ``resolve_review_pipeline``.
* :mod:`ralphman.settings.store` — ``SettingsStore``.
* :mod:`ralphman.settings.args` — ``build_ralph_args``.
"""

from __future__ import annotations

from .args import build_ralph_args
from .defaults import (
    DATA_DIR,
    DEFAULTS,
    LEGACY_LOOP_PROMPT,
    LOOP_PROMPT_MAX,
    SETTINGS_FILE,
    STALE_LOOP_PROMPTS,
    default_settings,
    instance_suffix,
    settings_path,
)
from .store import SettingsStore
from .validation import (
    resolve_review_pipeline,
    validate_review_pipeline,
    validate_settings,
)

__all__ = [
    "DATA_DIR",
    "DEFAULTS",
    "LEGACY_LOOP_PROMPT",
    "LOOP_PROMPT_MAX",
    "SETTINGS_FILE",
    "STALE_LOOP_PROMPTS",
    "SettingsStore",
    "build_ralph_args",
    "default_settings",
    "instance_suffix",
    "resolve_review_pipeline",
    "settings_path",
    "validate_review_pipeline",
    "validate_settings",
]