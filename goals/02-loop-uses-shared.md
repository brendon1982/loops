# Goal 02: ralph2 sheds its vendored copies in favour of the shared layer

The v2 loop carries vendored copies of the API client, duplicates,
normalization, prompts, and constants (commit `6c08ea0`). With the
shared layer in place (goal 00) and the chat rewired (goal 01), v2's
copies are redundant: v2 is the successor loop and should import the
shared canonical modules. The file-based progress fallbacks
(`context.py`, `progress_notes.py`) are loop-only concerns and STAY in
the loop — they are not shared.

Depends on goals 00 and 01.

## What to build

1. **`ralph2/api.py` shrinks to a thin binding:**
   - Import `api_request`, `resolve_model`, `chat`, and the token/
     temperature constants from `shared.api_client`.
   - Keep a v2-specific `chat()` wrapper (or re-export with a partial)
     that passes `tools=TOOLS` from `tools.loop_registry_v2`, so
     `ralph2/engine.py` call sites are unchanged.
   - Re-export the names `ralph2/engine.py` and tests currently import
     from `ralph2.api`, so no engine changes are needed beyond imports.

2. **Delete the vendored modules** `ralph2/duplicates.py`,
   `ralph2/normalization.py`, `ralph2/prompts.py`, `ralph2/constants.py`
   and rewire their importers (`engine.py`, `settings.py`,
   `progress_notes.py`, tests) to `shared/`.

3. **Keep in the loop (do NOT move to shared):**
   - `ralph2/context.py` — the system-prompt builder; it imports
     `shared.prompts.DEFAULT_PROMPT` for the fallback text and keeps
     its `read_text` file helper for the fallback path.
   - `ralph2/progress_notes.py` — the PROGRESS.md fallback writers;
     they import `shared.normalization`.
   These are the standalone-mode fallbacks (no store → file); the
   production scheduler path always passes a `ProgressStore` and never
   touches them. Update their docstrings to say they are loop-only
   fallbacks, not vendored copies.

4. **Tests:** update any test importing the deleted modules; add a
   test asserting `ralph2.api`'s chat binding sends
   `loop_registry_v2.TOOLS` (core + `progress_update`, no board tools).

## Acceptance criteria

- [ ] `ralph2/duplicates.py`, `normalization.py`, `prompts.py`,
      `constants.py` no longer exist; no code imports them.
- [ ] `ralph2/api.py` contains no duplicated HTTP/retry logic — it
      delegates to `shared.api_client`.
- [ ] The v2 chat binding test passes: the loop's tool list is core +
      `progress_update` only.
- [ ] Full ralph2 suite passes (47 tests, adjusted for deletions);
      full workspace suite passes.
- [ ] `ralph/` untouched; `tools/` registries untouched.

## Additional information

- `ralph2/context.py` and `progress_notes.py` deliberately remain file
  based: standalone `run_loop` calls without a `ProgressStore` (CLI
  use, tests, `tools/verify_log_exporter.py`) still work. Do not make
  `progress_store` mandatory.
- The loop moves under `ralphman/` in goal 03 — do not relocate
  anything in this goal; only change imports and delete the vendored
  copies.
- `tools/verify_log_exporter.py` imports `ralph2.settings`/`sinks`/
  `engine`; those imports stay valid until goal 03.
