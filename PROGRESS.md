# Progress

## Iteration: remove chat tool-call round limit

- Inspected `ralphman/chat_engine.py`: `run_chat_turn` capped tool rounds at
  `MAX_TOOL_ROUNDS = 8` and stopped with a "(chat turn stopped after N tool
  rounds)" message.
- Removed the cap: the loop is now `while True` and keeps executing tool calls
  until the model returns a reply without tool calls. Deleted the
  `MAX_TOOL_ROUNDS` constant and the stop message.
- Added unit test `test_tool_rounds_are_not_limited` in
  `ralphman/tests/test_chat_engine.py`: a turn with 20 tool rounds completes
  and the final reply is returned.
- Verified: `python -m unittest tests.test_chat_engine` -> 13 tests OK;
  `tests.test_chat_endpoints`, `tests.test_chats`, `tests.test_settings`
  (78 tests) and `tests.test_server` (13 tests) all pass.

Goal achieved: the chat no longer limits how many tool calls can be made,
with passing unit tests.