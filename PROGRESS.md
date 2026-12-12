# Progress

## Goal: Split ralphman/tests/test_chat_endpoints.py — DONE

- Inventoried the 534-line file: 25 tests in one `ChatEndpointsTest`
  class sharing a ThreadingHTTPServer fixture, `_request` helper, and
  `_fake_turn`/`_wait_turn` helpers.
- Created `ralphman/tests/chat_endpoints_helpers.py` (130 lines) with
  the shared base class `ChatEndpointsTest`, `_request`, `TEST_POLL_INTERVAL`,
  `_PATH_ATTRS`, and module imports/sys.path setup (mirrors the
  `chats_helpers.py` convention).
- Split tests into three sibling modules (test names unchanged):
  - `test_chat_endpoints_catalogue.py` (184 lines) — list/create/get/delete
    chat endpoints (10 tests).
  - `test_chat_endpoints_messages.py` (190 lines) — send/stop/turn-failure
    endpoints (10 tests).
  - `test_chat_endpoints_reorder.py` (109 lines) — position/reorder
    endpoint (5 tests).
- Deleted the original `test_chat_endpoints.py`.
- Verified: `python -m unittest ralphman.tests.test_chat_endpoints_catalogue
  ralphman.tests.test_chat_endpoints_messages
  ralphman.tests.test_chat_endpoints_reorder` → Ran 25 tests, OK
  (same count as before the split).
- Removed `ralphman/tests/test_chat_endpoints.py` from the ALLOWLIST in
  `tests/test_file_size_guardrail.py`; guardrail test passes.
- `ralphman.tests.test_module_split` still passes (14 tests OK).
- All new files are well under the 500-line limit.