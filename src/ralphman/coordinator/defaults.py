#!/usr/bin/env python3
"""Default providers for the coordinator's injectable seams.

The production defaults the :class:`~ralphman.coordinator.core.Coordinator`
falls back to when the wiring layer (or a test) does not inject its
own: the workspace root, the data directory, and the settings provider.
"""

from __future__ import annotations

import os


def _default_workspace():
    try:
        import ralphman.paths as paths
        return paths.ROOT_DIR
    except Exception:  # noqa: BLE001 - the cwd is the fallback
        return os.getcwd()


def _default_data_dir():
    """The server's data directory (where the durable databases live)."""
    try:
        import ralphman.paths as paths
        return paths.DATA_DIR
    except Exception:  # noqa: BLE001 - the cwd is the fallback
        return os.getcwd()


def _default_settings() -> dict:
    """The production settings provider: the server's settings store."""
    try:
        import ralphman.chat_api as chat_api
        return chat_api.get_settings()
    except Exception:  # noqa: BLE001 - defaults keep the run alive
        return {}
