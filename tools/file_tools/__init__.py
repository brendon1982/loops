"""The file and shell tool surface.

The tools the agent calls to touch the workspace and the shell, one
module each:

- ``read_file.py`` — ``read_file``: read a text file by line range.
- ``write_file.py`` — ``write_file``: create or overwrite a file.
- ``edit_file.py`` — ``edit_file``: exact-match find/replace edits.
- ``search_file.py`` — ``search_file``: pattern search with context.
- ``read_image.py`` — ``read_image``: read an image file.
- ``read_skill.py`` — ``read_skill``: read a skill's instructions.
- ``run_command.py`` — ``run_command``: run a non-interactive shell
  command.
- ``shell_aware_tools.py`` — the shell-aware prompt/tool descriptions
  the chat engine and loop assemble around these tools.

The path-guard audit for the workspace-escape guards lives in
``docs/tool-path-guards.md``; the shared dispatch core is in
``tools/core/``.
"""
