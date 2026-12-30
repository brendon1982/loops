"""Shared link-tool core behind the ``feature_link`` and ``goal_link`` tools.

The feature- and goal-linking tools are one parameterized behavior:
strip ids, validate the kind, add/remove/list via the store, format the
result. The real per-entity differences (entity noun, the id field name,
which store accessors resolve and mutate links, which accessor fetches
the other side's title) are supplied per module through the accessors
mapping consumed by :func:`run_link_tool`.

The tools are pure functions taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus their
arguments, and returning a model-visible result string. Errors are
always ``error: ...`` strings; no exception escapes a tool.
"""

from __future__ import annotations

#: The allowed link kinds (mirrors ralphman.board.LINK_KINDS).
LINK_KINDS = ("depends_on", "related_to")


def fmt_link_list(store, entity_id: str, links: list[dict], noun: str,
                  title_getter) -> str:
    """The entity's link list as a result string, titles resolved.

    ``title_getter(other_id)`` fetches the linked entity's record; a
    failed lookup degrades the title to ``(deleted)``.
    """
    if not links:
        return "%s %s: no links" % (noun, entity_id)
    lines = []
    for link in links:
        other = link["to_id"] if link["direction"] == "out" else link["from_id"]
        try:
            title = title_getter(other)["title"]
        except Exception:  # noqa: BLE001 — the target entity is gone
            title = "(deleted)"
        lines.append("  - %s %s %s (%s)" % (
            link["direction"], link["kind"], other, title))
    return "%s %s links:\n%s" % (noun, entity_id, "\n".join(lines))


def run_link_tool(store, entity_id, link_to, kind, remove, noun: str,
                  id_field: str, accessors: dict) -> str:
    """Add, remove, or list the links of one entity.

    ``accessors`` maps the logical operation to the store method name
    this entity uses: ``get`` (existence check / title lookup),
    ``add``, ``remove`` and ``list``. ``noun`` and ``id_field`` supply
    the entity wording ("feature"/"goal") and the required-id error
    text.
    """
    get = getattr(store, accessors["get"])
    add = getattr(store, accessors["add"])
    remove_link = getattr(store, accessors["remove"])
    list_links = getattr(store, accessors["list"])
    entity_id = str(entity_id or "").strip()
    if not entity_id:
        return "error: %s_id is required" % id_field
    link_to = str(link_to or "").strip() or None
    kind = str(kind or "").strip() or None
    remove = bool(remove)

    try:
        get(entity_id)  # existence check
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    try:
        if remove:
            if kind is None:
                return ("error: kind is required when removing "
                        "(depends_on, related_to)")
            if kind not in LINK_KINDS:
                return ("error: invalid kind %r (allowed: %s)"
                        % (kind, ", ".join(LINK_KINDS)))
            links = remove_link(entity_id, link_to, kind=kind)
        elif link_to or kind:
            if not link_to:
                return "error: link_to is required when adding a link"
            if kind is None:
                return ("error: kind is required when adding a link "
                        "(depends_on, related_to)")
            if kind not in LINK_KINDS:
                return ("error: invalid kind %r (allowed: %s)"
                        % (kind, ", ".join(LINK_KINDS)))
            links = add(entity_id, link_to, kind)
        else:
            links = list_links(entity_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    return fmt_link_list(store, entity_id, links, noun, get)
