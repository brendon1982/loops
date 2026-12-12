# Progress

## Goal: consolidate the chat system prompt default to a single source — DONE

### Changes

1. **`ralphman/chat_engine/context.py`** — removed the duplicated
   `CHAT_SYSTEM_PROMPT` literal. It is now an alias of the canonical copy:
   `CHAT_SYSTEM_PROMPT = _DEFAULTS["chatSystemPrompt"]`, where `_DEFAULTS`
   comes from `ralphman.settings.defaults` via the codebase's dual-import
   pattern (try package-qualified `ralphman.settings.defaults`, fall back
   to plain `settings.defaults`). Direction documented in a comment:
   `defaults.py` owns the text; `context.py` aliases it as a safety net
   for hand-built settings dicts. No import cycle (defaults.py imports
   only `shared.constants`).

2. **`ralphman/tests/test_chat_engine_system.py`** — added
   `test_default_prompt_is_single_sourced_from_settings_defaults`
   asserting `chat_engine.CHAT_SYSTEM_PROMPT == DEFAULTS["chatSystemPrompt"]`
   (verified they are also the *same object*, `is`-identical).

### Verification

- Both import styles verified: package-qualified (`from ralphman...`) and
  plain (`ralphman/` on sys.path) resolve to the same text.
- Empty-string / whitespace fallback preserved:
  `chat_system_prompt({"chatSystemPrompt": ""})` and `{"  "}` both return
  the default text; custom values still pass through stripped.
- Targeted tests pass: `test_chat_engine_system`, `test_chat_engine_turn`
  (includes the existing empty-string fallback test),
  `test_settings_defaults` — 40 tests OK.
- Full suite: 2025 tests, 1 failure — `test_board_sse`
  `test_card_channel_receives_polled_goal_db_events`, a timing-sensitive
  SSE polling test unrelated to this refactor; it passes when run alone
  (13/13 OK). Pre-existing flake, not caused by this change.