#!/usr/bin/env python3
"""Shared helpers for the queue-dispatch test modules.

Split out of the former ``test_queue_dispatch.py`` (split by area):
the harness (sandboxed chat store, fake engine turn, drain waits) is
shared by the lifecycle tests (``test_queue_dispatch.py``) and the
batch-drain tests (``test_queue_dispatch_batch.py``).

The engine turn is faked via the ``chat_api.chat_engine.run_chat_turn``
injection point (the documented seam); the chat store is the real
``ChatStore`` over a sandboxed temp dir.
"""

from __future__ import annotations

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Per-module guards (network + chat-store flush), installed below.
# The client tripwire is installed per test by ``QueueDispatchTest``
# itself (a helper module's setUpModule never runs — unittest runs the
# test module's hooks), and idempotently by the consumer modules that
# also install it in their own setUpModule.
from ralphman.shared import chat_store_guard, client_tripwire, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.chat_api  # noqa: E402
chat_api = ralphman.chat_api  # noqa: F811
from ralphman.chat_support import chat_classifier  # noqa: E402
import ralphman.paths as paths  # noqa: E402
from ralphman.chat_support import turns as turn_manager_module  # noqa: E402
from db_template import ChatTemplateMixin  # noqa: E402
from ralphman.queue_dispatch import arm_queue_dispatch  # noqa: E402

def wait_until(predicate, timeout=5.0, interval=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def settle(seconds=0.3):
    """Give completion hooks and dispatch threads time to run."""
    time.sleep(seconds)


class QueueDispatchTest(ChatTemplateMixin, unittest.TestCase):
    """Dispatch after turn end, in order, with the fixed guards."""

    def setUp(self):
        # Per-test copy of the pre-migrated chat catalogue plus an
        # opened store over it (``ChatTemplateMixin`` — the schema
        # migration runs once per class, not per test).
        super().setUp()
        # Client tripwire: nothing in a service-layer test may reach a
        # real model call; the harness's fake engine turn must serve
        # every dispatch, so a seam miss raises here instead of issuing
        # an HTTP request to an inference engine. Idempotent.
        client_tripwire.setUpModule()
        # The turn manager memoizes its stop store on first use; the
        # module-level manager outlives this test's sandbox, so a
        # memoized store from a previous test would be closed here.
        turn_manager_module.manager._stop_store = None
        # Point ``paths.get_chat_store()`` (what the dispatcher's hook
        # resolves) at this test's store; ``configure()`` is not run,
        # the store is swapped directly per the documented contract.
        paths.chat_store = self.store
        self.manager = turn_manager_module.manager
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        # Every external boundary the turn worker can reach is faked:
        # the engine seam above, the auto-classifier's model call
        # (``chat_classifier._test_chat_fn``; with the seam left unset
        # a default-title chat would publish a classify job whose
        # consumer could reach the real API client), and the durable
        # events log (the classify publish goes nowhere; a test that
        # needs to observe jobs installs its own log, and every
        # publish-capable base sets the log on every alias of the
        # module the production code can bind).
        # A raising fake, never None: with the seam unset the engine
        # of classification falls back to the real API client.
        def _no_classify_call(*args, **kwargs):
            raise AssertionError("real classify model call attempted")

        self._orig_classify_fn = chat_classifier._test_chat_fn
        chat_classifier._test_chat_fn = _no_classify_call
        self._orig_logs = {}
        for module_name in ("events_log", "ralphman.events_log"):
            module = sys.modules.get(module_name)
            if module is not None and hasattr(module, "set_default_log"):
                # The ``_default_log`` global lives in the package's
                # ``default`` submodule, not the ``__init__`` facade
                # (which re-exports the setter only).
                submodule = sys.modules.get(module_name + ".default")
                self._orig_logs[module_name] = getattr(
                    submodule, "_default_log", None)
                module.set_default_log(None)
        self.seen = []  # user_text of every engine turn, in order
        self.seen_attachments = []  # user_attachments of each engine turn

    def tearDown(self):
        client_tripwire.tearDownModule()
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        chat_classifier._test_chat_fn = self._orig_classify_fn
        for module_name, log in self._orig_logs.items():
            sys.modules[module_name].set_default_log(log)
        self.manager.cancel_all()
        self.manager.wait_all(timeout=5.0)
        # ``cancel_all()`` sets the module-level shutdown event, which
        # the engine's cancel check consults; clear it here (after all
        # workers have finished) so later tests' turns are not killed
        # by this test's teardown.
        turn_manager_module.shutdown_event.clear()
        self.manager._turns.clear()
        self.manager._completions.clear()
        self.manager._stop_store = None
        # The dispatcher's armed set is module state; empty it so one
        # test's armed chat cannot suppress the next test's arming.
        from ralphman.queue_dispatch import _armed
        _armed.clear()
        paths.chat_store = None
        # Late stragglers: the manager teardown above (and any late
        # worker thread) can construct a chat store through
        # ``paths.get_chat_store()`` after this test's store is closed
        # (``ChatTemplateMixin.tearDown``, which runs after this one).
        # Close any such store now so its flush thread cannot outlive
        # the test — the guard still records the miss.
        chat_store_guard.close_leaked_stores()
        # (The store itself is closed and the per-test directory
        # removed by ``ChatTemplateMixin.tearDown``.)

    # -- helpers -----------------------------------------------------------

    def _create_chat(self, title="Q") -> str:
        return self.store.create_chat(title)["id"]

    def _install_fake_turn(self, on_enter=None, fail_texts=()):
        """Fake the engine: record the turn's user input; hook/block.

        ``self.seen`` records ONE entry per engine turn: the single
        ``user_text`` string, or the batch list of texts when the turn
        was fed through the ``user_messages`` seam (the batch-drain
        contract). ``on_enter(text_or_texts)`` runs at the start of
        each engine turn (the test blocks there to queue messages
        mid-turn). Turns whose text is in ``fail_texts`` raise instead
        of replying. Every delivered text (single or batch) is
        persisted as a user message, exactly as the real engine does.
        """
        on_enter = on_enter or (lambda text: None)

        def fake_turn(*, store, chat_id, user_text, user_attachments=None,
                      user_messages=None, **kwargs):
            index = len(self.seen)
            if user_messages is not None:
                texts = [item.get("text") for item in user_messages]
                self.seen.append(texts)
                for item in user_messages:
                    store.add_message(chat_id, "user", item.get("text"),
                                      attachments=item.get("attachments"))
            else:
                texts = user_text
                self.seen.append(user_text)
                self.seen_attachments.append(user_attachments)
                store.add_message(chat_id, "user", user_text,
                                  attachments=user_attachments)
            on_enter(texts)
            if isinstance(texts, str) and texts in fail_texts:
                raise RuntimeError("engine exploded on %r" % texts)
            store.add_message(chat_id, "assistant", "reply-%d" % index)
            return {"reply": "reply-%d" % index}

        chat_api.chat_engine.run_chat_turn = fake_turn

    def _send(self, chat_id, text):
        chat_api.send_chat_message(chat_id, text)

    def _enqueue_armed(self, chat_id, text, attachments=None):
        """Queue a message and arm the dispatcher (as send does)."""
        self.store.enqueue(chat_id, text, attachments)
        arm_queue_dispatch(chat_id)

    def _drained(self, chat_id):
        """Wait for the completion hook's deferred dispatch to settle.

        The hook re-arms BEFORE dispatching, so the armed set is the
        authoritative "dispatch still pending" signal while the
        dispatch thread runs; waiting on it (plus the queue actually
        empty) avoids the false green of a not-yet-started dispatch.
        """
        from ralphman.queue_dispatch import _armed
        return wait_until(
            lambda: not self.manager.is_running(chat_id)
            and chat_id not in _armed
            and not self.store.list_queued(chat_id))
