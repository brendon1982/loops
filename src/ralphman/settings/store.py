#!/usr/bin/env python3
"""Settings persistence (load/save) for RalphMan.

Split out of the former ``ralphman/settings.py`` monolith. The store owns
the settings file path: pass ``path`` for an explicit file, or ``instance``
to derive the instance-suffixed path via :func:`ralphman.settings.settings_path`.
"""

from __future__ import annotations

import json
import os
import tempfile

from .defaults import DATA_DIR, default_settings, settings_path
from .validation import validate_settings


class SettingsStore:
    """Abstraction over settings persistence.

    The public surface (load/save/path) is the contract callers rely on;
    alternative backends can implement the same methods and be dropped in
    (duck-typed, mirroring :class:`chats.ChatStore`). The store owns the
    settings file path: pass ``path`` for an explicit file, or ``instance``
    to derive the instance-suffixed path via :func:`settings_path` (the
    single place instance-suffixed settings paths are built).
    """

    def __init__(self, path: str = None, instance=None):
        if path is not None:
            self.path = path
        else:
            self.path = settings_path(instance)

    def load(self) -> dict:
        """Load settings from disk, merged over the defaults.

        A missing or unreadable file yields the defaults; a corrupt file
        raises ValueError so the UI can surface it.
        """
        if not os.path.isfile(self.path):
            return default_settings()
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            raise ValueError("Could not read settings file: %s" % exc) from exc
        return validate_settings(data)

    def save(self, data) -> dict:
        """Validate and atomically write settings. Returns the saved settings."""
        settings = validate_settings(data)
        directory = os.path.dirname(self.path)
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix="settings-", suffix=".tmp",
                                        dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(settings, fh, indent=2)
                fh.write("\n")
            os.replace(tmp_path, self.path)
        except OSError:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
        return settings
