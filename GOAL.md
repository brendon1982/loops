# Goal: Split ralphman/tests/test_chats.py

`ralphman/tests/test_chats.py` is 877 lines. Split it into per-area test
modules, mirroring the `ralphman/chats/` package layout (base, store,
messages, compactions).

## Steps

1. Read the file in chunks; inventory the tests and shared fixtures.
2. Check how `test_chat_engine.py` was split (see
   `ralphman/tests/test_chat_engine_*.py` and `chat_engine_helpers.py`)
   and follow the same conventions.
3. Move shared fixtures into a `conftest.py` or shared helper module.
4. Distribute the tests into modules like `test_chats_store.py`,
   `test_chats_messages.py`, `test_chats_compactions.py`. Keep test
   names unchanged.
5. Delete the original file once everything is moved.
6. Run the chats tests and confirm the same count passes as before.
7. Remove `ralphman/tests/test_chats.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py`.
8. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: same tests, same assertions, nothing skipped or deleted.
- No new test file over 500 lines.