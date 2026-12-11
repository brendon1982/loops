# Progress — Goal 2: Auto-classify chat titles

## Status: COMPLETE

## What was built

1. **Migration** (`ralphman/migrations/chat_migrations.py`): migration 0002
   adds `classified INTEGER NOT NULL DEFAULT 0` to the `chats` catalogue
   table (via `migrations.add_column`, backfills existing rows). Bumps
   `user_version` to 2.

2. **Store** (`ralphman/chats.py`):
   - `is_classified(chat_id)` — read the guard flag;
   - `mark_classified(chat_id)` — idempotent set;
   - `claim_classification(chat_id)` — atomic conditional UPDATE
     (`WHERE classified = 0`), so concurrent workers cannot
     double-classify; flushes immediately for durability.
   - `list_chats`/`get_chat` deliberately do NOT expose `classified`
     (UI contract unchanged).

3. **Classifier** (`ralphman/chat_classifier.py`, new):
   - `maybe_classify_chat(store, chat_id, settings, chat_fn=None)` —
     cheap guard (classified flag + default-title check + non-empty
     history + in-flight set), atomic claim, one-shot daemon thread.
   - `classify_chat(...)` — trims history (first 4 messages, capped
     content), reuses `chat_engine.build_chat_messages`, one
     `shared.api_client.chat()` call with `tools=[]` and the title
     prompt; renames via goal 1's shared `chat_api.rename_chat`
     (store rename + `chat_updated` SSE event).
   - Failures: logged to stderr, claim released (`classified = 0`) so a
     later turn can retry; never breaks or delays a turn.
   - `clean_title` normalises model output (quotes, whitespace, 80-char
     cap); `is_default_title` matches "New Chat" / "Chat N" / empty.
   - `_test_chat_fn` module-level test seam for faking the model call.

4. **Trigger** (`ralphman/chat_api.py`): the turn worker's `run()` calls
   `chat_classifier.maybe_classify_chat(store, chat_id, settings)` after
   `run_chat_turn` returns successfully (state = "completed"), wrapped
   in its own try/except so classification can never affect the turn.

## Tests

New `ralphman/tests/test_chat_classifier.py` (8 tests): first turn
classifies exactly once with `chat_updated` published; second turn does
not re-trigger; model failure leaves title/turn intact and allows
retry; manually renamed chat is not classified; empty chat is not
classified; `classified` survives store reopen; title cleaning; default
title detection.

Updated `ralphman/tests/test_chats.py`: the old-bootstrap catalogue
migration test now expects migration 0002's `classified` column (the
old test asserted the schema was byte-identical after migration, which
is no longer true with a real schema change).

## Verification

- `python run_tests.py` — all suites pass (Python + JS), including the
  new classifier tests run repeatedly to check for flakiness (one
  publish-after-store-write race in the test was found and fixed by
  draining the event queue inside the wait predicate).