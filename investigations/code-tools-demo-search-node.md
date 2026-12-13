# Demo: `code_search_node` against the real repo

Run on 2026-02-14 against the whole workspace (Git Bash, Windows).
Performance: whole-workspace searches complete in ~0.75s with a warm
tree cache (first cold run ~1.1-2.0s including parsing every file),
comfortably under the 2-second budget.

## `long_function` with `min_lines=50`

```text
long_function parse_args ralph/cli.py:26-206  181 lines
long_function run_iteration ralph/iteration.py:76-427  352 lines
long_function main ralph/main.py:31-178  148 lines
long_function run_agent ralphman/agent/runner.py:149-277  129 lines
long_function _run_iteration ralphman/agent/runner.py:324-390  67 lines
long_function _execute_calls ralphman/agent/runner.py:395-461  67 lines
long_function handle_board_get ralphman/board_api/routes.py:58-119  62 lines
long_function handle_board_post ralphman/board_api/routes.py:174-333  160 lines
long_function send_chat_message ralphman/chat_api.py:209-298  90 lines
long_function send_chat_message::run ralphman/chat_api.py:226-288  63 lines
long_function resume_chat_turn ralphman/chat_api.py:302-368  67 lines
long_function handle_chats_post ralphman/chat_api.py:406-459  54 lines
long_function build_chat_messages ralphman/chat_engine/context.py:146-259  114 lines
long_function _make_compact_fn ralphman/chat_engine/tools_fn.py:54-105  52 lines
long_function run_chat_turn ralphman/chat_engine/turn.py:68-390  323 lines
long_function ChatStore::__init__ ralphman/chats/store.py:46-159  114 lines
long_function PipelineMixin::_execute_round ralphman/coordinator/pipeline.py:134-209  76 lines
long_function _to_event ralphman/log_exporter.py:91-143  53 lines
long_function LogExporter::_build_config ralphman/log_exporter.py:314-365  52 lines
long_function run_loop ralphman/loop/engine.py:90-238  149 lines
... 56 more matches not shown (cap: 20 results).
Skipped 1 file(s) with syntax errors.
```

76 functions in the repo have bodies of 50+ lines; the cap shows the
true total. The skipped file is `tests/fixtures/code_tools/broken.py`
(the intentional syntax-error fixture).

## `todo_comment` across the workspace

```text
todo_comment  tests/fixtures/code_tools/queries_sample.py:117-117  # TODO: fix this later
todo_comment  tests/fixtures/code_tools/queries_sample.py:122-122  # FIXME: this is broken
todo_comment  tools/code/ts_queries.py:48-48  #: Substrings that mark a comment as a TODO/FIXME note.
Skipped 1 file(s) with syntax errors.
```

Note the third hit: the tool's own docstring in `ts_queries.py`
mentions "TODO" in a comment, so it matches. That is expected
behavior for a text-marker query.

## `bare_except` across the workspace (first 20 of 59)

```text
bare_except  ralph_feeder.py:29-30  line 29: except <type>: body is pass
bare_except _write_loop_pid ralph_feeder.py:162-163  line 162: except <type>: body is pass
bare_except _clear_loop_pid ralph_feeder.py:169-170  line 169: except <type>: body is pass
bare_except PipelineEventSink::_write ralphman/agent/sinks.py:111-112  line 111: except <type>: body is pass
bare_except  ralphman/board_api/_common.py:39-40  line 39: except <type>: body is pass
bare_except _publish_goal_transition ralphman/board_api/_common.py:99-100  line 99: except <type>: body is pass
bare_except _publish_feature_transition ralphman/board_api/_common.py:111-112  line 111: except <type>: body is pass
bare_except ChatConsumer::_run ralphman/chat_consumer.py:140-141  line 140: except <type>: body is pass
bare_except _make_chat_rename_fn::rename ralphman/chat_engine/tools_fn.py:37-38  line 37: except <type>: body is pass
bare_except _make_chat_rename_fn::rename ralphman/chat_engine/tools_fn.py:46-47  line 46: except <type>: body is pass
bare_except MessageOperations::_flush_timer_loop ralphman/chats/messages.py:211-215  line 211: except <type>: body is pass
bare_except MessageOperations::_flush_commits ralphman/chats/messages.py:235-236  line 235: except <type>: body is pass
bare_except MessageOperations::_flush_commits ralphman/chats/messages.py:252-253  line 252: except <type>: body is pass
bare_except ChatStore::_close_chat_connections ralphman/chats/store.py:423-424  line 423: except <type>: body is pass
bare_except ChatStore::_close_chat_connections ralphman/chats/store.py:427-428  line 427: except <type>: body is pass
bare_except ChatStore::close ralphman/chats/store.py:455-456  line 455: except <type>: body is pass
bare_except Coordinator::_run ralphman/coordinator/core.py:242-243  line 242: except <type>: body is pass
bare_except Coordinator::_run ralphman/coordinator/core.py:251-252  line 251: except <type>: body is pass
bare_except FeatureStateMixin::_reset_lagging_cursors ralphman/coordinator/feature_state.py:78-79  line 78: except <type>: body is pass
bare_except publish_pipeline ralphman/coordinator/publishing.py:33-34  line 33: except <type>: body is pass
... 39 more matches not shown (cap: 20 results).
Skipped 1 file(s) with syntax errors.
```

All 59 matches are typed-except clauses whose body is only `pass`
(the "and/or" rule: bare type OR pass-only body). The repo has no
truly bare `except:` clauses.

## `class_inheriting` with `base=Exception`

```text
class_inheriting CardNotFoundError ralphman/board/_common.py:105-105  base: Exception
class_inheriting FeatureNotFoundError ralphman/board/_common.py:109-109  base: Exception
class_inheriting TurnCancelled ralphman/chat_engine/context.py:260-260  base: Exception
class_inheriting ChatNotFoundError ralphman/chats/base.py:73-73  base: Exception
class_inheriting ChatStoreClosedError ralphman/chats/base.py:77-77  base: Exception
class_inheriting MigrationError ralphman/migrations/core.py:96-96  base: Exception
class_inheriting TurnBusyError ralphman/turns.py:37-37  base: Exception
class_inheriting HandleResolutionError tools/code/ts_adapter.py:155-155  base: Exception
class_inheriting UnsupportedLanguageError tools/code/ts_languages.py:16-16  base: Exception
Skipped 1 file(s) with syntax errors.
```

## Error behavior (verified)

- Unknown kind: `Unknown kind 'bogus'. Valid kinds: long_function,
  bare_except, class_inheriting, todo_comment.`
- Missing base: `kind 'class_inheriting' requires the 'base' parameter
  (the class name to search for).`
- No matches: `No matches for kind 'long_function'. Try a different
  kind or widen the path.`
