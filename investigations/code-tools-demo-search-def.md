# code_search_def demo

Searches the whole workspace for real symbols.

## code_search_def(name='EventLog')

```
EventLog  ralphman/events_log/store.py:60-347
Skipped 1 file(s) with syntax errors.
```

## code_search_def(name='SchedulerService')

```
SchedulerService  tests/fixtures/code_tools/sample.py:8-17
Skipped 1 file(s) with syntax errors.
```

## code_search_def(name='run')

```
send_chat_message::run  ralphman/chat_api.py:225-288
resume_chat_turn::run  ralphman/chat_api.py:322-365
DispatcherDrainTest::test_shutdown_with_in_flight_delivery_exits_bounded::run  ralphman/tests/test_consumer_shutdown_dispatcher.py:90-92
ShutdownDrainTest::test_worker_catches_store_closed_error::run  ralphman/tests/test_shutdown_drain.py:104-121
ShutdownDrainTest::test_shutdown_all_drains_turns_before_closing_store::run  ralphman/tests/test_shutdown_drain.py:204-220
WatchDispatcherTest::start_blocking_turn::run  ralphman/tests/test_watch_dispatcher.py:124-126
DeliveryMixin::_resume_worker::run  ralphman/watch_dispatcher/delivery.py:160-166
SchedulerService::run  tests/fixtures/code_tools/sample.py:11-13
Skipped 1 file(s) with syntax errors.
```

## code_search_def(name='code_outline')

```
code_outline  tools/code_outline.py:159-243
Skipped 1 file(s) with syntax errors.
```

## code_search_def(name='get_tree')

```
get_tree  tools/code/ts_cache.py:27-45
Skipped 1 file(s) with syntax errors.
```
