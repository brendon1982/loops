"""The chat and subagent tool surface.

The tools registered for the chat loop and the subagent runner, plus
the registries that build their ``TOOLS`` lists:

- ``chat_registry.py`` — builds the chat loop's ``TOOLS`` list.
- ``chat_rename.py`` — the ``chat_rename`` tool (chat-only).
- ``chat_scope.py`` — the ``chat_scope`` tool.
- ``compact.py`` — the ``compact`` tool and its spec helpers.
- ``subagent_registry.py`` — builds the subagent runner's registry.
- ``nudge.py`` — the tool-precedence nudge text the prompts inject.

``tools/support/browser_tools.py`` (browser tool specs) stays at the tools/
top level: it is shared by the chat registry, the loop registries, and
the subagent registry, so it belongs to no single family.
"""
