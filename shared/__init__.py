"""shared: the neutral layer for the Ralph inference API and loop helpers.

Dependency rule
---------------
``shared/`` imports nothing from ``ralph/``, ``ralphman/`` (including
``ralphman.loop``), or
the ``tools/`` registries (``tools.loop_registry``,
``tools.feature_board.loop_registry_v2``, ``tools.chat_support.chat_registry``). It is the neutral
layer that every consumer except the frozen v1 loop can use:

* the v2 loop (``ralphman/loop/``),
* the RalphMan chat (``ralphman/chat_engine.py``),
* future consumers.

The v1 package (``ralph/``) is frozen and keeps its own copies; it never
imports from here. Callers pass their own tool list into
:func:`shared.api_client.chat` — this package never picks a registry.
"""
