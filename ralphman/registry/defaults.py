#!/usr/bin/env python3
"""Registry-create defaults: the OS application-data dir and a free port.

A workspace create may omit its data location and its port; the store
resolves both here before validation, so the resolved values flow
through the normal absolute-path / uniqueness / range checks and are
stored like any explicit value. Resolution happens at create time
only — updates and explicit values are untouched.

The data location lives under the platform's application-data root,
joined with ``RalphMan/workspaces/<slug>`` where the slug is derived
from the workspace directory's basename (lowercased, non-alphanumerics
become ``-``). A collision with an existing entry's data dir gets a
deterministic disambiguator (``-2``, ``-3``, ... until unique against
the registry).

The port is the smallest integer at or above :data:`PORT_SCAN_BASE`
that is both unclaimed by the registry AND passes a best-effort OS
availability probe (a loopback bind succeeds) — bounded by
:data:`PORT_SCAN_LIMIT` so a pathological registry cannot loop. The
client-side form suggestion stays registry-only (browsers cannot
probe ports); the probe is a create-time nicety — the TOCTOU window
before the workspace actually launches is acceptable.
"""

from __future__ import annotations

import logging
import os
import re
import socket
import sys

logger = logging.getLogger(__name__)

#: The first port the scan tries (matches the client-side suggestion).
PORT_SCAN_BASE = 8000

#: The scan's upper bound: the valid TCP port range ends here.
PORT_SCAN_LIMIT = 65535

#: The application-name and per-workspace segments under the root.
_APP_SEGMENT = "RalphMan"
_WORKSPACES_SEGMENT = "workspaces"

#: The slug fallback for a workspace directory whose basename is empty
#: (a drive root like ``C:\\`` on Windows).
_EMPTY_SLUG = "root"

#: Anything that is not a lowercase letter or digit becomes ``-``.
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def platform_app_data_root(environ=None) -> str:
    """The platform's application-data root directory.

    Windows: ``%APPDATA%`` (falling back to the user's home directory
    when the variable is unset). macOS: ``~/Library/Application
    Support``. Linux (and anything else): ``~/.local/share``.

    ``environ`` is an injectable mapping of environment variables
    (tests pass a fake); ``None`` means the real ``os.environ``.
    """
    if environ is None:
        environ = os.environ
    if os.name == "nt":
        return environ.get("APPDATA") or os.path.expanduser("~")
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support")
    return os.path.join(home, ".local", "share")


def workspace_slug(workspace_directory) -> str:
    """The registry slug for one workspace directory.

    The directory's basename (trailing separators stripped so a
    directory path like ``C:\\ws\\`` still slugs as ``ws``),
    lowercased with runs of non-alphanumerics collapsed to ``-``.
    An empty result (a drive root) falls back to ``root``.
    """
    path = str(workspace_directory or "").strip().rstrip("\\/")
    basename = os.path.basename(path) or path
    slug = _NON_ALNUM_RE.sub("-", basename.lower())
    return slug or _EMPTY_SLUG


def default_data_dir(workspace_directory, existing_data_dirs=None,
                     app_data_root=None, environ=None) -> str:
    """Resolve the data location for one workspace directory.

    ``<platform application-data root>/RalphMan/workspaces/<slug>``
    (see :func:`platform_app_data_root` and :func:`workspace_slug`).
    When the result collides (normcase-compared) with one of
    ``existing_data_dirs``, a ``-2``/``-3``/... suffix is appended
    until the candidate is unique.

    ``app_data_root`` overrides the platform root (test seam);
    ``environ`` is forwarded to :func:`platform_app_data_root`.
    The directory is NOT created — resolution is pure string
    computation; the workspace server creates it when it first runs.
    """
    base = os.path.join(
        app_data_root if app_data_root is not None
        else platform_app_data_root(environ=environ),
        _APP_SEGMENT, _WORKSPACES_SEGMENT,
        workspace_slug(workspace_directory))
    base = os.path.normpath(base)
    taken = {os.path.normcase(d) for d in (existing_data_dirs or ())}
    candidate = base
    suffix = 2
    while os.path.normcase(candidate) in taken:
        candidate = "%s-%d" % (base, suffix)
        suffix += 1
    return candidate


def probe_port_free(port, host="127.0.0.1") -> bool:
    """Best-effort OS availability probe for one candidate port.

    Attempts an AF_INET SOCK_STREAM bind of ``host``:``port`` and
    closes the socket immediately (no SO_REUSEADDR games, no holding
    it). Returns ``True`` only when the bind succeeds. Any ``OSError``
    — including ``PermissionError`` / WinError access-denied (a
    privileged port on Unix, an excluded Hyper-V/WinNAT range on
    Windows) — means "skip this port", never a hard error: a failed
    probe is logged at debug (with ``exc_info``) and reported as ``False``.
    The probe never raises.
    """
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind((host, port))
        return True
    except OSError:
        logger.debug("port probe failed for port %s; skipping",
                     port, exc_info=True)
        return False
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                logger.debug("closing probe socket for port %s failed",
                             port, exc_info=True)


def default_port(existing_entries, probe=None) -> int:
    """Resolve the port for a new entry: the smallest free scan port.

    ``existing_entries`` is any iterable of registry entry dicts (or
    plain ports); the returned port is the smallest integer in
    ``[PORT_SCAN_BASE, PORT_SCAN_LIMIT]`` that both no entry claims and
    passes ``probe``. ``probe`` is a ``port -> bool`` callable (test
    seam); ``None`` means :func:`probe_port_free`, the real best-effort
    bind probe. A port claimed in the registry is skipped WITHOUT
    consulting the probe; any exception from ``probe`` is treated as a
    skip (logged at debug with ``exc_info``), never fatal. The scan is
    bounded by :data:`PORT_SCAN_LIMIT`, so a registry dense enough to
    exhaust the range raises ``ValueError`` (which the route layer maps
    to 400) instead of looping.
    """
    if probe is None:
        probe = probe_port_free
    taken = set()
    for entry in existing_entries or ():
        port = entry.get("port") if isinstance(entry, dict) else entry
        if isinstance(port, int) and not isinstance(port, bool):
            taken.add(port)
    for port in range(PORT_SCAN_BASE, PORT_SCAN_LIMIT + 1):
        if port in taken:
            continue
        try:
            if probe(port):
                return port
        except Exception:  # probe contract broken; treat as skip, not fatal
            logger.debug("port probe raised for port %s; skipping",
                         port, exc_info=True)
    raise ValueError(
        "no free port between %d and %d for a new workspace"
        % (PORT_SCAN_BASE, PORT_SCAN_LIMIT))
