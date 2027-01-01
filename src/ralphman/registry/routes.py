#!/usr/bin/env python3
"""HTTP routes for the control plane's workspace registry API.

``/api/workspaces`` CRUD, mirroring the house route convention: the
server router delegates path matching here, and this module maps store
exceptions onto status codes —

* :class:`WorkspaceNotFoundError` → 404;
* :class:`DuplicateEntryError` → 409 (the entry collides with another,
  or the entry's instance is running and must be stopped first);
* :class:`RegistryError` / malformed JSON / bad types → 400.

The store is resolved through ``get_registry_store()`` on every request,
so reconfiguring the data dir (``paths.configure()``) is honoured — the
same resolution discipline the board/chat routes follow.

Instance supervision lives in :mod:`~ralphman.registry.launch` and is
exposed under ``/api/workspaces/<id>/start|stop|status``. The
workspace page back-channel — ``/api/workspaces/<id>/peers`` (the other
registry entries) and the SSE stream ``/api/workspaces/<id>/events``
— lives in :mod:`~ralphman.registry.backchannel`; a successful
create/update/delete or instance start/stop broadcasts a fresh peers
snapshot to every open stream. The drift
check (``/api/workspaces/<id>/drift``, and the registry-wide
``/api/workspaces/drift``) compares an entry's declared layout against
the filesystem — see :mod:`~ralphman.registry.drift`. Deleting an
entry while its instance is running is refused with 409: the launch
manager's running-check gates the delete (see ``handle_registry_delete``).
"""

from __future__ import annotations

import json
import logging
from urllib.parse import unquote

logger = logging.getLogger(__name__)

# Plain import, like every other route module: the handler is served
# from ``server.py``, whose ``paths`` binding is always the top-level
# module object. A package-qualified import here could bind a twin
# module that ``paths.configure()`` never touches, sending registry
# writes to the real data directory instead of the configured one.
import ralphman.paths as paths

from . import backchannel
from .drift import check_entry_drift, check_registry_drift
from .store import (
    DuplicateEntryError,
    RegistryError,
    RegistryStore,
    WorkspaceNotFoundError,
)

__all__ = [
    "get_registry_store",
    "get_launch_manager",
    "handle_registry_get",
    "handle_registry_post",
    "handle_registry_put",
    "handle_registry_delete",
    "handle_workspace_instance_get",
    "handle_workspace_instance_post",
    "handle_registry_drift_get",
    "handle_peers_get",
    "handle_peers_events_get",
]

#: URL prefixes of the instance-supervision sub-routes.
_STATUS_SUBPATH = "/status"
_START_SUBPATH = "/start"
_STOP_SUBPATH = "/stop"
_DRIFT_SUBPATH = "/drift"
_PEERS_SUBPATH = "/peers"

#: Fields a create/update body may carry. ``id``, ``created`` and
#: ``updated`` are store-owned and never accepted from a request body.
_UPDATABLE_FIELDS = ("name", "workspace_directory", "data_dir",
                     "worktree_root", "dist_dir", "launch_command",
                     "port")


def get_launch_manager():
    """Return the module-level LaunchManager, constructing it on first use.

    Lazy construction keeps ``import registry`` free of side effects:
    nothing is spawned until an instance is actually started. Tests may
    replace ``paths.launch_manager`` directly (e.g. with a manager
    built on a fake spawner); this function honours that. Like the
    registry store, ``paths.configure()`` drops the slot so a
    reconfigured data dir gets a fresh manager.
    """
    manager = getattr(paths, "launch_manager", None)
    if manager is None:
        from .launch import LaunchManager
        manager = LaunchManager()
        paths.launch_manager = manager
    return manager


def get_registry_store() -> RegistryStore:
    """Return the module-level RegistryStore, constructing it on first use.

    Lazy construction keeps ``import registry`` free of side effects:
    the registry database is not created until an entry is accessed
    (or ``paths.configure()`` points the module at a new data dir).
    Tests may replace ``paths.registry_store`` directly; this function
    honours that.
    """
    store = getattr(paths, "registry_store", None)
    if store is None:
        import os
        store = RegistryStore(
            os.path.join(paths.DATA_DIR, "registry.db"),
            journal_mode=paths.registry_journal_mode)
        paths.registry_store = store
    return store


def _peers_snapshot(exclude_id: str) -> list:
    """The registry entries other than ``exclude_id``, as peer records.

    Each peer is ``{"id", "name", "port", "running"}``; ``running`` is
    the launch manager's pid-liveness answer for the entry.
    """
    store = get_registry_store()
    manager = get_launch_manager()
    peers = []
    for entry in store.list_entries():
        if entry["id"] == exclude_id:
            continue
        peers.append({"id": entry["id"],
                      "name": entry["name"],
                      "port": entry["port"],
                      "running": manager.status(entry)["status"] == "running"})
    return peers


def _publish_peers_updated() -> None:
    """Broadcast a fresh full peers snapshot to every open stream.

    Best-effort: an in-memory bus publish failure must never break the
    registry mutation that already succeeded.
    """
    try:
        backchannel.publish_peers_updated(_peers_snapshot)
    except Exception:  # noqa: BLE001 - publishing is best-effort
        logger.debug("peers snapshot publish failed", exc_info=True)


def handle_peers_get(handler, path: str, parsed) -> None:
    """Serve GET /api/workspaces/<id>/peers (the back-channel peer list).

    Returns ``{"peers": [...]}`` for every registry entry except the
    caller's; an unknown/invalid id 404s like the rest of the prefix.
    The cross-origin header is emitted by the control plane router.
    """
    store = get_registry_store()
    workspace_id, subpath = _split_instance_subpath(path)
    if subpath != _PEERS_SUBPATH:
        return handler._send_error_json("Not found", 404)
    try:
        store.get_entry(workspace_id)
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    return handler._send_json({"peers": _peers_snapshot(workspace_id)})


def handle_peers_events_get(handler, path: str, parsed) -> None:
    """Serve GET /api/workspaces/<id>/events (the back-channel SSE stream).

    Unknown/invalid ids 404 like the rest of the prefix; a valid id
    streams peers snapshots until the client disconnects or the control
    plane shuts down (see :mod:`~ralphman.registry.backchannel`).
    """
    store = get_registry_store()
    workspace_id, subpath = _split_instance_subpath(path)
    if subpath != "/events":
        return handler._send_error_json("Not found", 404)
    try:
        store.get_entry(workspace_id)
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    backchannel.serve_peers_events(handler, workspace_id, _peers_snapshot)


def _body_dict(handler) -> dict:
    """Parse and type-check the request body; returns a plain dict."""
    try:
        body = json.loads(handler._read_body() or b"{}")
    except ValueError as exc:
        raise ValueError("Request body must be valid JSON.") from exc
    if not isinstance(body, dict):
        raise ValueError("Request body must be a JSON object.")
    return body


def _validate_field_types(body: dict, strict: bool) -> None:
    """Type-check the recognised fields of a create/update body.

    ``strict`` (create) rejects unknown fields and wrong types outright;
    the per-field type checks themselves live in the store, which owns
    the validation rules.
    """
    for field in _UPDATABLE_FIELDS:
        if field in body:
            continue
        if strict and field == "name":
            raise ValueError("name is required.")
    unknown = [key for key in body if key not in _UPDATABLE_FIELDS]
    if unknown:
        raise ValueError(
            "Unknown field(s): %s. Allowed: %s."
            % (", ".join(sorted(unknown)), ", ".join(_UPDATABLE_FIELDS)))


def handle_registry_get(handler, path: str, parsed) -> None:
    """Serve GET /api/workspaces, /api/workspaces/drift, /<id>."""
    store = get_registry_store()
    if path == "/api/workspaces":
        return handler._send_json({"workspaces": store.list_entries()})
    remainder = unquote(path[len("/api/workspaces/"):])
    if remainder == "drift":
        # Registry-wide drift check: the entry ids are 32-hex, so
        # "drift" can never be a real id — check it before the id
        # lookup so the aggregate endpoint stays reachable.
        return handler._send_json(check_registry_drift(store.list_entries()))
    try:
        return handler._send_json(store.get_entry(remainder))
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)


def handle_registry_drift_get(handler, path: str, parsed) -> None:
    """Serve GET /api/workspaces/<id>/drift (one entry's drift report).

    The report shape comes from :func:`~ralphman.registry.drift.
    check_entry_drift`: verdict ``ok``/``drift``, the findings, and the
    checked paths. A 404 means the entry does not exist — drift itself
    is always a 200 payload, never an error status.
    """
    store = get_registry_store()
    workspace_id, subpath = _split_instance_subpath(path)
    if subpath != _DRIFT_SUBPATH:
        return handler._send_error_json("Not found", 404)
    try:
        entry = store.get_entry(workspace_id)
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    return handler._send_json(check_entry_drift(entry))


def handle_registry_post(handler, path: str, parsed) -> None:
    """Serve POST /api/workspaces (create one entry)."""
    store = get_registry_store()
    try:
        body = _body_dict(handler)
        _validate_field_types(body, strict=True)
        entry = store.create_entry(
            name=body.get("name"),
            workspace_directory=body.get("workspace_directory"),
            data_dir=body.get("data_dir"),
            worktree_root=body.get("worktree_root"),
            dist_dir=body.get("dist_dir"),
            launch_command=body.get("launch_command"),
            port=body.get("port"))
        _publish_peers_updated()
        return handler._send_json(entry, 201)
    except DuplicateEntryError as exc:
        return handler._send_error_json(str(exc), 409)
    except (RegistryError, ValueError) as exc:
        return handler._send_error_json(str(exc), 400)


def handle_registry_put(handler, path: str, parsed) -> None:
    """Serve PUT /api/workspaces/<id> (update one entry)."""
    store = get_registry_store()
    workspace_id = unquote(path[len("/api/workspaces/"):])
    try:
        body = _body_dict(handler)
        _validate_field_types(body, strict=False)
        kwargs = {field: body[field] for field in _UPDATABLE_FIELDS
                  if field in body}
        entry = store.update_entry(workspace_id, **kwargs)
        _publish_peers_updated()
        return handler._send_json(entry)
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except DuplicateEntryError as exc:
        return handler._send_error_json(str(exc), 409)
    except (RegistryError, ValueError) as exc:
        return handler._send_error_json(str(exc), 400)


def _split_instance_subpath(path: str):
    """Split ``/api/workspaces/<id>/<sub>`` into (id, subpath).

    ``subpath`` is empty when the path names only the entry — the
    CRUD routes use that form; the instance routes use the sub-paths
    ``start`` / ``stop`` / ``status``.
    """
    remainder = unquote(path[len("/api/workspaces/"):])
    if "/" in remainder:
        workspace_id, subpath = remainder.split("/", 1)
        return workspace_id, "/" + subpath
    return remainder, ""


def handle_registry_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/workspaces/<id> (forget one entry).

    Refused with 409 while the entry's instance is running: the launch
    manager's running-check gates the delete so a workspace this
    control plane is serving can never be forgotten out from under it.
    Only instances this control plane launched count — an externally
    started server on the entry's port does not block deletion.
    """
    store = get_registry_store()
    workspace_id, subpath = _split_instance_subpath(path)
    if subpath:
        return handler._send_error_json("Not found", 404)
    try:
        entry = store.get_entry(workspace_id)
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    manager = get_launch_manager()
    if manager.is_running(workspace_id):
        return handler._send_error_json(
            "Cannot delete workspace %r while its instance is running "
            "(pid held by the launch manager). Stop it first."
            % entry["name"], 409)
    try:
        store.delete_entry(workspace_id)
    except WorkspaceNotFoundError as exc:
        # Lost a race against a concurrent delete; same 404 as above.
        return handler._send_error_json(str(exc), 404)
    _publish_peers_updated()
    return handler._send_json({"ok": True})


def handle_workspace_instance_get(handler, path: str, parsed) -> None:
    """Serve GET /api/workspaces/<id>/status (one instance's status)."""
    store = get_registry_store()
    workspace_id, subpath = _split_instance_subpath(path)
    if subpath != _STATUS_SUBPATH:
        return handler._send_error_json("Not found", 404)
    try:
        entry = store.get_entry(workspace_id)
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    manager = get_launch_manager()
    return handler._send_json(manager.status(entry))


def handle_workspace_instance_post(handler, path: str, parsed) -> None:
    """Serve POST /api/workspaces/<id>/start and /stop (supervision)."""
    store = get_registry_store()
    workspace_id, subpath = _split_instance_subpath(path)
    if subpath not in (_START_SUBPATH, _STOP_SUBPATH):
        return handler._send_error_json("Not found", 404)
    try:
        entry = store.get_entry(workspace_id)
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    manager = get_launch_manager()
    try:
        if subpath == _START_SUBPATH:
            result = manager.launch(entry)
        else:
            result = manager.stop(entry)
    except RuntimeError as exc:
        # A launch that cannot spawn (spawn failure, already running):
        # 409 with the manager's message; the instance state is
        # unchanged.
        return handler._send_error_json(str(exc), 409)
    except OSError as exc:
        logger.warning("instance %s spawn failed", entry["name"],
                       exc_info=True)
        return handler._send_error_json(
            "Failed to launch instance %r: %s" % (entry["name"], exc),
            409)
    if subpath == _STOP_SUBPATH:
        _publish_peers_updated()
        return handler._send_json(result)
    # Start: the manager raises on a failed spawn, so a returned
    # result means the process was spawned; "stopped" here would mean
    # the process died between spawn and the status probe — report it
    # as a 500 with the manager's status payload rather than hiding it.
    if result["status"] == "running":
        _publish_peers_updated()
    return handler._send_json(result,
                              200 if result["status"] == "running" else 500)
