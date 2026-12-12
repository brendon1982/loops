"""Shared helpers for the per-area tool test modules."""

import os


def detect_test_shell():
    """Return (argv_list, kind) for a shell usable in tests."""
    if os.name == "nt":
        return [os.environ.get("COMSPEC", "cmd.exe")], "cmd"
    return ["/bin/sh"], "posix"
