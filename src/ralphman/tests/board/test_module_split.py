#!/usr/bin/env python3
"""Smoke test for the module split of ``server.py``.

Imports every module the monolith was split into and asserts the public
names each one owns still exist, so a bad split (a moved function that
went missing, a renamed global, a broken import) fails fast.

Run with:  python -m unittest ralphman.tests.board.test_module_split -v
"""

import os
import sys
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.board_api  # noqa: E402
board_api = ralphman.board_api  # noqa: F811
import ralphman.chat_api  # noqa: E402
chat_api = ralphman.chat_api  # noqa: F811
from ralphman.chat_api import routes as chat_api_routes  # noqa: E402
from ralphman.chat_support import chat_classifier  # noqa: E402
from ralphman.consumers import chat as chat_consumer  # noqa: E402
import ralphman.consumers as consumer_loop  # noqa: E402
import ralphman.coordinator  # noqa: E402
coordinator = ralphman.coordinator  # noqa: F811
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.goals_api  # noqa: E402
goals_api = ralphman.goals_api  # noqa: F811
from ralphman.server_support import index_render  # noqa: E402
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.processes  # noqa: E402
processes = ralphman.processes  # noqa: F811
import ralphman.scheduler_service as scheduler_service  # noqa: E402
import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811
import ralphman.watch_dispatcher as watch_dispatcher  # noqa: E402
import ralphman.sse  # noqa: E402
sse = ralphman.sse  # noqa: F811


class ModuleSplitSmokeTest(unittest.TestCase):
    def assert_names(self, module, names):
        for name in names:
            self.assertTrue(hasattr(module, name),
                            "%s missing from %s" % (name, module.__name__))

    def test_paths(self):
        self.assert_names(paths, [
            "configure", "get_chat_store", "get_board_store",
            "get_settings_store",
            "APP_DIR", "STATIC_DIR", "ROOT_DIR", "RUNS_DIR",
            "INSTANCE", "DATA_DIR", "CHAT_DB_FILE",
            "BOARD_DB_FILE", "chat_store", "settings_store", "board_store",
            "scheduler", "coordinator", "log_exporter",
            "watch_dispatcher", "chat_consumer",
        ])

    def test_coordinator(self):
        self.assert_names(coordinator, [
            "Coordinator",
        ])

    def test_processes(self):
        self.assert_names(processes, [
            "shutdown_all", "_shutdown_all_once", "CONSUMER_DRAIN_TIMEOUT",
        ])

    def test_scheduler_service(self):
        self.assert_names(scheduler_service, [
            "resolve_loop_instructions", "_build_loop_settings",
            "_run_card_loop", "get_scheduler",
            "get_log_exporter", "scheduler_status", "scheduler_start",
            "scheduler_stop", "scheduler_stop_current",
            "scheduler_force_progress_current",
            "get_coordinator", "coordinator_status_payload",
            "coordinator_start", "coordinator_stop",
            "system_start", "system_stop", "system_status",
        ])

    def test_board_api(self):
        self.assert_names(board_api, [
            "validate_card_id", "board_snapshot", "create_board_card",
            "get_board_card", "update_board_card", "delete_board_card",
            "move_board_card", "stop_board_card", "card_events",
            "card_history", "board_history",
            "BOARD_CHANNEL", "CARD_CHANNEL_PREFIX",
        ])

    def test_events_log(self):
        self.assert_names(events_log, [
            "EventLog", "publish", "publish_transition", "read_events",
            "ack", "set_default_log", "get_default_log",
            "GOAL_TRANSITION_TOPIC", "FEATURE_TRANSITION_TOPIC",
            "CHAT_CLASSIFY_TOPIC", "RETENTION_DAYS", "MAX_ROWS",
        ])

    def test_chat_classifier(self):
        self.assert_names(chat_classifier, [
            "maybe_classify_chat", "classify_chat", "clean_title",
            "is_default_title", "build_classify_messages",
            "release_claim", "MAX_CLASSIFY_MESSAGES",
            "is_chat_missing_error", "ChatClassificationGone",
        ])

    def test_chat_consumer(self):
        self.assert_names(chat_consumer, [
            "ChatConsumer", "CONSUMER_NAME", "POLL_INTERVAL",
            "MAX_ATTEMPTS",
        ])

    def test_consumer_loop(self):
        self.assert_names(consumer_loop, [
            "HANDLED", "IGNORED", "FAILED", "MAX_FAILURES",
            "consume_rows",
        ])

    def test_sse(self):
        self.assert_names(sse, [
            "serve_sse", "validate_sse_channel",
            "SSE_HEARTBEAT_SECONDS", "sse_shutdown",
        ])

    def test_chat_api(self):
        self.assert_names(chat_api, [
            "list_chats", "create_chat", "get_chat", "delete_chat",
            "send_chat_message", "stop_chat_turn", "get_settings",
            "chat_engine", "turn_manager_module", "event_bus_module",
        ])

    def test_chat_api_routes(self):
        self.assert_names(chat_api_routes, [
            "handle_chats_get", "handle_chats_post", "handle_chats_delete",
        ])

    def test_goals_api(self):
        self.assert_names(goals_api, [
            "list_runs", "read_run", "validate_run_id",
            "MAX_FILE_SIZE",
        ])

    def test_index_render(self):
        self.assert_names(index_render, ["_render_index"])

    def test_watch_dispatcher(self):
        self.assert_names(watch_dispatcher, [
            "WatchDispatcher", "CONSUMER_NAME", "POLL_INTERVAL",
        ])

    def test_server_keeps_handler_and_main(self):
        self.assert_names(server, ["RalphManHandler", "main"])


if __name__ == "__main__":
    unittest.main()
