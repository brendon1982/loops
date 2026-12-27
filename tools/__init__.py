"""Tool implementations for the Ralph loop.

Each tool lives in its own module. The shared dispatch core lives in
`tools.core`; `tools.chat_support.chat_registry` and `tools.loop_registry` build the
public API (`TOOLS`, `execute_tool`, `tool_metadata`) for the chat and
the Ralph loops respectively.
"""
