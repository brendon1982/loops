# Progress

## Goal: Document the SQLite migrations utility

Status: COMPLETE

- Added to `ralphman/migrations.py` module docstring:
  - "How to add a migration" section (append a `Migration` with the next
    version number to the relevant `Schema`, use the helper functions,
    add a step-up test);
  - explicit "never edit a shipped migration" rule in the append-only
    bullet;
  - "Registered schemas" section pointing at `"chats"`
    (`data/chats.db`) and `"chat-messages"` (`data/chats/chat-<id>.db`),
    registered by `chat_migrations.py`.
  - Purpose, fresh-database-from-0 (no snapshot), and helper list were
    already present; verified against the actual code.
- Added a "Schema migrations" section to `ralphman/README.md` after the
  Layout section (~20 lines): where migrations live, append-only rule,
  how to add one, how to run the migration tests, link to the module
  docstring.
- Verified: all `ralphman/tests` modules pass (30 migration tests, plus
  chat/server/settings/etc.) and `test_ralph_feeder.py` passes (27
  tests). No behavioural changes — docstring and README only.