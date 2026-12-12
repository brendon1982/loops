# Goal: Split ralphman/chats.py and ralphman/chat_engine.py

Two large files in the chat cluster:
- `ralphman/chats.py` — 871 lines, ~34 methods.
- `ralphman/chat_engine.py` — 858 lines.

Split each so no file exceeds ~500 lines.

## Steps

1. Read both files; identify the natural seams in each (storage vs.
   session management in `chats.py`; turn handling vs. context/compaction
   vs. tool dispatch in `chat_engine.py` — adjust to what the code
   actually does).
2. Split each into a package or sibling modules, keeping public APIs
   unchanged (re-export from `__init__.py` if you use a package).
3. Update imports across the repo (`search_file` for `chats` and
   `chat_engine`).
4. Run the chat-related tests (`test_chats.py`, `test_chat_engine.py` or
   their split successors, `test_chat_endpoints.py`,
   `test_chat_classifier.py`) and the full suite; all must pass.
5. Verify no new module exceeds 500 lines.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- All existing tests must pass unchanged.