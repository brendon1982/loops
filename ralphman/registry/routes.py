#!/usr/bin/env python3
"""HTTP routes for the control plane's workspace registry API.

``/api/workspaces`` CRUD, mirroring the house route convention: the
server router delegates path matching here, and this module maps store
exceptions onto status codes —

* :class:`WorkspaceNotFoundError` → 404;
* :class:`DuplicateEntryError` → 409 (the entry collides with another);
* :class:`RegistryError` / malformed JSON / bad types → 400.

The store is resolved through ``get_registry_store()`` on every request,
so reconfiguring the data dir (``paths.configure()``) is honoured — the
same resolution discipline the board/chat routes follow.

Delete seam: deleting an entry while its server instance is running
must be refused, but the control plane has no launch manager yet (the
registry is registry-only by design). When instance supervision lands,
wire its running-check here (or into the store's ``delete_entry``) and
answer 409; see ``RegistryStore.delete_entry``.
"""

from __future__ import annotations

import json
from urllib.parse import unquote

# Plain import, like every other route module: the handler is served
# from ``server.py``, whose ``paths`` binding is always the top-level
# module object. A package-qualified import here could bind a twin
# module that ``paths.configure()`` never touches, sending registry
# writes to the real data directory instead of the configured one.
import paths

from .store import (
    DuplicateEntryError,
    RegistryError,
    RegistryStore,
    WorkspaceNotFoundError,
)

__all__ = [
    "get_registry_store",
    "handle_registry_get",
    "handle_registry_post",
    "handle_registry_put",
    "handle_registry_delete",
]

#: Fields a create/update body may carry. ``id``, ``created`` and
#: ``updated`` are store-owned and never accepted from a request body.
_UPDATABLE_FIELDS = ("name", "workspace_directory", "data_dir",
                     "worktree_root", "port")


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
    """Serve GET /api/workspaces and /api/workspaces/<id>."""
    store = get_registry_store()
    if path == "/api/workspaces":
        return handler._send_json({"workspaces": store.list_entries()})
    workspace_id = unquote(path[len("/api/workspaces/"):])
    try:
        return handler._send_json(store.get_entry(workspace_id))
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)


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
            port=body.get("port"))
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
        return handler._send_json(entry)
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except DuplicateEntryError as exc:
        return handler._send_error_json(str(exc), 409)
    except (RegistryError, ValueError) as exc:
        return handler._send_error_json(str(exc), 400)


def handle_registry_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/workspaces/<id> (forget one entry)."""
    store = get_registry_store()
    workspace_id = unquote(path[len("/api/workspaces/"):])
    try:
        # Seam: the future launch manager must refuse deletion while the
        # workspace's instance is running (answer 409 then). The
        # registry is registry-only until then — nothing to ask.
        store.delete_entry(workspace_id)
        return handler._send_json({"ok": True})
    except WorkspaceNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
