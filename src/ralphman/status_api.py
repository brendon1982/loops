#!/usr/bin/env python3
"""Instance identity status: which workspace directory, data dir,
instance name, and port this server instance serves.

N instances run side by side (one server process per workspace), so
users need a machine-readable way to tell them apart. This module
answers that question on demand; the handler routes it to ``GET
/api/status`` and the UI surfaces it in the page header.

Every value is read from ``paths`` (attribute access) at request
time, so ``paths.configure()`` is always honoured; the port and host
are the ones the server actually bound (the server object stashes
them at construction — see ``server.RalphManServer``).
"""

from __future__ import annotations

import os


def instance_status(server=None) -> dict:
    """Return this instance's identity: workspace directory, data dir,
    instance name, host, and port.

    ``workspace_directory`` and ``data_directory`` are absolute
    (``paths`` keeps them absolute already; ``abspath`` is a safety
    net). ``instance`` is ``None`` for the default (unsuffixed)
    instance. ``host`` and ``port`` are the values the server bound
    to listen on; when no server object is handed in (or it carries
    no recorded address) they fall back to ``None``. ``control_plane``
    is the URL of this workspace's control-plane registry entry
    (``--control-plane-url``), stashed on the server by ``server.py``;
    ``None`` when unset or when no server object is handed in.
    """
    import ralphman.paths as paths

    host, port = _bound_address(server)
    return {
        "workspace_directory": os.path.abspath(str(paths.ROOT_DIR)),
        "data_directory": os.path.abspath(str(paths.DATA_DIR)),
        "instance": paths.INSTANCE,
        "host": host,
        "port": port,
        "control_plane": getattr(server, "control_plane_url", None),
    }


def port_in_use_message(host, port) -> str:
    """The actionable message printed when binding the listen port fails.

    A taken port is the expected failure when several instances run
    side by side (every instance except the first defaults to port
    8000): the message names the address that could not be bound and
    points at ``--port``, so the operator does not have to read a bare
    bind traceback.
    """
    return (
        "Cannot start RalphMan: port %s on %s is already in use.\n"
        "Another process is listening there (often another RalphMan\n"
        "instance). Start this instance on a free port instead, e.g.:\n"
        "    --port <free port>"
        % (port, host)
    )


def _bound_address(server):
    """Return the ``(host, port)`` the server bound to listen on.

    ``RalphManServer`` stashes the bound address on itself at
    construction (see ``server.py``); any other object (or a missing
    one) yields ``(None, None)`` — the endpoint still reports the
    identity fields.
    """
    host = getattr(server, "bound_host", None)
    port = getattr(server, "bound_port", None)
    if host is None and port is None:
        # Fall back to the stdlib's own view of the bound socket, so
        # a plain ``ThreadingHTTPServer`` (or the test server) still
        # reports real values.
        socket_value = getattr(server, "server_address", None)
        if isinstance(socket_value, tuple) and len(socket_value) == 2:
            host, port = socket_value
    return host, port
