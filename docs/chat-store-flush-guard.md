# ChatStore flush-timer leak guardrail

Every `ChatStore` starts a daemon thread (`chat-store-flush`) that
sleeps in short slices until the store is closed. A test that
constructs a store and never closes it leaves that thread ticking for
the rest of the process: it pins sqlite connections and temp dirs, and
it corrupts any later test that patches the global `time` module. The
parallel runner isolates modules into separate processes, so a
cross-module tripwire cannot catch these leaks — the guard must be
installed **per module**, the same rule as `src/ralphman/shared/network_guard.py`.

## Mechanism

`src/ralphman/shared/chat_store_guard.py` provides `setUpModule` / `tearDownModule`
plus two helper functions. A store-constructing test module installs
the guard next to its network guard:

```python
from shared import chat_store_guard, network_guard

def setUpModule():
    network_guard.setUpModule()
    chat_store_guard.setUpModule()

def tearDownModule():
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()
```

At install time the guard wraps `chats.ChatStore.__init__` and
`.close`:

* **Construction** records the store together with the test that built
  it. Attribution walks the unittest stack for the `TestCase.run`
  frame; stores constructed on worker threads (consumer drain threads,
  turn workers) are attributed through `TestCase.run` /
  `_Outcome.testPartExecutor` wrappers that stamp the running test on
  the thread. A first-tick hook in the flush-timer loop
  (`src/ralphman/chats/messages.py`) proves the thread actually started —
  the production seam is observation-only and can never kill the timer.
* **`close()`** marks the record closed.
* **`tearDownModule`** sweeps: every record whose `close()` never ran
  is a violation — recorded *before* the straggler is closed, so the
  cleanup can never mask the miss — then every flush thread is joined
  and re-checked. Any violation is reported by injecting a synthetic
  failing test into the module's `TestResult`, naming the leaking
  store path and the test that constructed it. There is no
  environment-variable escape hatch; the guard never weakens itself.

Self-tests for the guard live in `src/ralphman/shared/tests/test_chat_store_guard.py`.

## Fixing a module the guard indicts

The failing message names the test and the store path. Two repair
shapes cover everything observed so far:

1. **The test owns the store** — close it in the test's (or base
   class's) `tearDown`, e.g. `chat_engine_helpers.ChatEngineTestCase`
   closes its store before restoring paths.
2. **The store is built lazily as a side effect** (`paths.configure()`
   builds one; watchdog sweeps resolve it through
   `paths.get_chat_store()`; late worker threads do the same after the
   test's own store is closed). For these, `close_leaked_stores()` —
   which closes every recorded unclosed store and marks it closed — is
   called from the test's own `tearDown` (`queue_dispatch_helpers`,
   both watchdog bases), or the base closes `paths.chat_store` itself
   (`test_server_configure`, `test_server_shutdown`). Closing it
   before the guard's sweep counts as owning it; the guard only fails
   stores nobody closed.

## Rollout

Installed in the 56 store-constructing modules/helpers under
`src/ralphman/tests/` (chats, chat-engine, chat-endpoints, classifier,
queue-dispatch, watchdog, consumer-shutdown, server configure/shutdown,
watch-dispatcher modules and the shared test helpers — modules sharing
a helper base inherit its installation) and the two `tools/` scripts
that construct stores (`tools/chat_support/test_chat_rename.py`,
`tools/chat_support/test_compact.py`). Modules that do not construct stores do not
install the guard; any new module that starts constructing a `ChatStore`
(or calls `paths.configure()` with a sandboxed data dir) should install
it the same way.

## Verification

* Single-process: `python run_tests.py` — green with the guard ON.
* Parallel: `python run_tests_parallel.py` — green with the guard ON.
* Leak detection was demonstrated by temporarily leaking a store in
  `test_chats_base.py`: the module failed with a message naming the
  leaking test (`TimeBasedFlushTest.test_close_flushes_pending_writes`)
  and the store path; the demo line was removed afterwards.