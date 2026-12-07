"""Shared network guard for the test suite.

A missed mock previously sent a test to http://example and hung until the
harness timeout. ``setUpModule``/``tearDownModule`` in each test module
install this guard so tests fail fast instead of reaching the network.
"""

import socket
import unittest

import ralph

_REAL_CREATE_CONNECTION = socket.create_connection


def _blocked_create_connection(*args, **kwargs):
    raise AssertionError(
        "test attempted a real network connection; "
        "patch ralph.chat or ralph.api_request"
    )


def setUpModule():
    socket.create_connection = _blocked_create_connection


def tearDownModule():
    socket.create_connection = _REAL_CREATE_CONNECTION


__all__ = ["setUpModule", "tearDownModule", "NetworkGuardTests"]


class NetworkGuardTests(unittest.TestCase):
    def test_unpatched_chat_fails_fast(self):
        with self.assertRaises(AssertionError):
            ralph.chat(
                "http://example",
                "",
                "fake",
                [{"role": "user", "content": "x"}],
            )
