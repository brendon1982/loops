# Progress — Goal 91 (durable queue contract) — COMPLETE

## Done

1. **Contract module** (`ralphman/events_log/contract.py`): TypedDicts per
   event kind, `make_*` producer constructors, `ContractError`, consumer-side
   `decode_event` (raises on shape mismatch, logs with seq/channel/ids first
   per goal 77) plus per-consumer helpers. Re-exported from
   `events_log/__init__.py`.
2. **Producers coupled** (payloads via contract constructors):
   `board_api/_common.py`, `scheduler_publish.py`, `coordinator/publishing.py`,
   `chat_classifier.py`.
3. **Consumers coupled** (decode via contract): `watch_dispatcher/core.py`
   (ContractError -> FAILED -> retry/dead-letter), `chat_consumer.py` /
   `pipeline_consumer.py` (ContractError -> IGNORED, preserving "malformed
   job is acked").
4. **Shape tests** (`ralphman/tests/test_events_contract.py`, 22 tests):
   every event kind round-trips through the real producer path -> decoder;
   negative cases rejected with ContractError; rejection logged with
   identifying ids; consumer outcomes verified.
5. **mypy guardrail** (`tests/test_mypy_contract_guardrail.py`): runs
   `python -m mypy --follow-imports=skip --ignore-missing-imports` over the
   contract module + its 7 coupled producers/consumers. HARD-FAILS when mypy
   is absent (message names `pip install -r requirements.txt`) — not a
   graceful skip. Scope choice documented in the test docstring (full-repo
   mypy explodes on legacy dual-import/mixin patterns). `mypy==2.4.1` added
   to `requirements.txt`.
6. **Fixed tests that hand-rolled payloads** (they now use the contract
   constructors, per the goal's "no side hand-rolls the payload shape"):
   `test_chat_classifier.py` (2 sites), `test_consumer_ack_contract.py`
   (1 site), `test_consumer_shutdown_dispatcher.py` (2 sites),
   `test_consumer_shutdown_pipeline.py` (3 sites). These were the 4 module
   failures in the first full run; all pass now.
7. **Full suite green**: `python run_tests.py` -> VERDICT: PASS
   (python: 153 modules, 1967 tests, 0 failures; js: 19 files, 0 failed).

## Notes

- mypy must run with `--follow-imports=skip --ignore-missing-imports`
  (without it, 482 pre-existing errors in unrelated legacy files).
- Behavior change (intended): a board row whose type is a card/feature event
  but lacks the record/id now raises ContractError -> FAILED (retry/
  dead-letter) instead of silently IGNORED. No existing test regressed.
