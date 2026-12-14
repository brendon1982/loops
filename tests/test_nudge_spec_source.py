"""The internal tool specs are the single source of truth for the nudge.

Three guarantees are enforced here:

1. Every spec in the core/code/readonly-code spec sets carries a
   ``short_description`` (the one-line capability text the nudge
   renders), so the nudge never degrades to the generic fallback line.
   (The chat registry's board/feature/compact/rename tools never render
   in the nudge, so they are exempt.)
2. The API-bound payload never leaks internal-only spec keys
   (``short_description``, ``nudge_section``) — checked live by building
   one payload through each API boundary with a faked transport.
3. The rendered nudge is byte-identical to the snapshot taken before
   the source-of-truth migration (same names, same one-liners, same
   order) for every registry.
"""

import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.code.descriptions import supported_languages_text
from tools.consolidation_registry import TOOLS as CONSOLIDATION_TOOLS
from tools.core import CORE_TOOL_SPECS, READONLY_CODE_TOOL_SPECS
from tools.core.api_spec import INTERNAL_SPEC_KEYS
from tools.chat_registry import TOOLS as CHAT_TOOLS
from tools.loop_registry import TOOLS as V1_TOOLS
from tools.loop_registry_v2 import TOOLS as V2_TOOLS
from tools.nudge import tool_precedence_nudge
from tools.review_registry import TOOLS as REVIEW_TOOLS

REGISTRIES = {
    "v1": V1_TOOLS,
    "v2": V2_TOOLS,
    "review": REVIEW_TOOLS,
    "consolidation": CONSOLIDATION_TOOLS,
    "chat": CHAT_TOOLS,
}

#: Registries whose every spec must carry a ``short_description``: the
#: core/code/readonly-code spec sets. Registry extras that never render
#: in the nudge (the chat registry's board/feature/compact/chat_rename
#: tools, the v2 loop and review registries' compact tool, the
#: consolidation registry's ``propose_goal``) are exempt.
NUDGE_REGISTRIES = {
    "v1": V1_TOOLS,
    "v2": V2_TOOLS,
    "review": REVIEW_TOOLS,
}

#: The nudge rendered for each registry BEFORE the migration, captured
#: from the hardcoded ``TOOL_DESCRIPTIONS`` table. The spec-driven
#: generator must reproduce these strings exactly.
EXPECTED_NUDGES = {
    "v1": """\
## Tool precedence

Use the most efficient tool for the job:
1. Code tools (Tree-sitter; supports Python, JavaScript, Go) — the most efficient way to work with code:
- code_outline: structural map of a file (classes, functions, methods with line ranges)
- code_symbol_at: which definition contains a given line
- code_search_def: find where a symbol is defined by exact name (workspace-wide)
- code_search_node: find code by shape (long functions, bare excepts, TODOs)
- code_edit_node: replace a whole function/class by its handle
- code_wrap_node: wrap a function body in the language's error-handling idiom or add a decorator
2. File tools — the most efficient way to work with files:
- read_file: read a file, optionally by line range, with a byte cap
- write_file: create or append to a file in one call
- edit_file: apply exact-match find/replace hunks to a file
- search_file: find a pattern in a file or directory, with context lines
Read whole regions, not fragments: when you have read fragments of the same file or region more than once, read the whole region in one `read_file(path, start_line, end_line)` call instead of slicing it with repeated partial reads.
3. run_command — last resort for file work: use it only when the file and code tools cannot do the job. It remains the right tool for tests, git, builds, and other shell operations.
PROTOCOL — when you call a tool, the same assistant message that carries the tool call must also carry its rationale in that message's content field. Do not send the tool call alone, and do not send the rationale as a separate message before it. Explain what you are doing or what you are trying to accomplish — a short sentence is enough. A tool call whose message content is empty is a protocol violation. If a previous tool result did not match what you expected, do not call the tool again the same way — re-read the last result first.""",
    "v2": """\
## Tool precedence

Use the most efficient tool for the job:
1. Code tools (Tree-sitter; supports Python, JavaScript, Go) — the most efficient way to work with code:
- code_outline: structural map of a file (classes, functions, methods with line ranges)
- code_symbol_at: which definition contains a given line
- code_search_def: find where a symbol is defined by exact name (workspace-wide)
- code_search_node: find code by shape (long functions, bare excepts, TODOs)
- code_edit_node: replace a whole function/class by its handle
- code_wrap_node: wrap a function body in the language's error-handling idiom or add a decorator
2. File tools — the most efficient way to work with files:
- read_file: read a file, optionally by line range, with a byte cap
- write_file: create or append to a file in one call
- edit_file: apply exact-match find/replace hunks to a file
- search_file: find a pattern in a file or directory, with context lines
Read whole regions, not fragments: when you have read fragments of the same file or region more than once, read the whole region in one `read_file(path, start_line, end_line)` call instead of slicing it with repeated partial reads.
3. run_command — last resort for file work: use it only when the file and code tools cannot do the job. It remains the right tool for tests, git, builds, and other shell operations.
PROTOCOL — when you call a tool, the same assistant message that carries the tool call must also carry its rationale in that message's content field. Do not send the tool call alone, and do not send the rationale as a separate message before it. Explain what you are doing or what you are trying to accomplish — a short sentence is enough. A tool call whose message content is empty is a protocol violation. If a previous tool result did not match what you expected, do not call the tool again the same way — re-read the last result first.""",
    "review": """\
## Tool precedence

Use the most efficient tool for the job:
1. Code tools (Tree-sitter; supports Python, JavaScript, Go) — the most efficient way to work with code:
- code_outline: structural map of a file (classes, functions, methods with line ranges)
- code_symbol_at: which definition contains a given line
- code_search_def: find where a symbol is defined by exact name (workspace-wide)
- code_search_node: find code by shape (long functions, bare excepts, TODOs)
2. File tools — the most efficient way to work with files:
- read_file: read a file, optionally by line range, with a byte cap
- search_file: find a pattern in a file or directory, with context lines
Read whole regions, not fragments: when you have read fragments of the same file or region more than once, read the whole region in one `read_file(path, start_line, end_line)` call instead of slicing it with repeated partial reads.
3. run_command — last resort for file work: use it only when the file and code tools cannot do the job. It remains the right tool for tests, git, builds, and other shell operations.
PROTOCOL — when you call a tool, the same assistant message that carries the tool call must also carry its rationale in that message's content field. Do not send the tool call alone, and do not send the rationale as a separate message before it. Explain what you are doing or what you are trying to accomplish — a short sentence is enough. A tool call whose message content is empty is a protocol violation. If a previous tool result did not match what you expected, do not call the tool again the same way — re-read the last result first.""",
    "consolidation": """\
## Tool precedence

Use the most efficient tool for the job:
1. Code tools (Tree-sitter; supports Python, JavaScript, Go) — the most efficient way to work with code:
- code_outline: structural map of a file (classes, functions, methods with line ranges)
- code_symbol_at: which definition contains a given line
- code_search_def: find where a symbol is defined by exact name (workspace-wide)
- code_search_node: find code by shape (long functions, bare excepts, TODOs)
2. File tools — the most efficient way to work with files:
- read_file: read a file, optionally by line range, with a byte cap
- search_file: find a pattern in a file or directory, with context lines
Read whole regions, not fragments: when you have read fragments of the same file or region more than once, read the whole region in one `read_file(path, start_line, end_line)` call instead of slicing it with repeated partial reads.
3. run_command — last resort for file work: use it only when the file and code tools cannot do the job. It remains the right tool for tests, git, builds, and other shell operations.
PROTOCOL — when you call a tool, the same assistant message that carries the tool call must also carry its rationale in that message's content field. Do not send the tool call alone, and do not send the rationale as a separate message before it. Explain what you are doing or what you are trying to accomplish — a short sentence is enough. A tool call whose message content is empty is a protocol violation. If a previous tool result did not match what you expected, do not call the tool again the same way — re-read the last result first.""",
    "chat": """\
## Tool precedence

Use the most efficient tool for the job:
1. Code tools (Tree-sitter; supports Python, JavaScript, Go) — the most efficient way to work with code:
- code_outline: structural map of a file (classes, functions, methods with line ranges)
- code_symbol_at: which definition contains a given line
- code_search_def: find where a symbol is defined by exact name (workspace-wide)
- code_search_node: find code by shape (long functions, bare excepts, TODOs)
- code_edit_node: replace a whole function/class by its handle
- code_wrap_node: wrap a function body in the language's error-handling idiom or add a decorator
2. File tools — the most efficient way to work with files:
- read_file: read a file, optionally by line range, with a byte cap
- write_file: create or append to a file in one call
- edit_file: apply exact-match find/replace hunks to a file
- search_file: find a pattern in a file or directory, with context lines
Read whole regions, not fragments: when you have read fragments of the same file or region more than once, read the whole region in one `read_file(path, start_line, end_line)` call instead of slicing it with repeated partial reads.
3. run_command — last resort for file work: use it only when the file and code tools cannot do the job. It remains the right tool for tests, git, builds, and other shell operations.
PROTOCOL — when you call a tool, the same assistant message that carries the tool call must also carry its rationale in that message's content field. Do not send the tool call alone, and do not send the rationale as a separate message before it. Explain what you are doing or what you are trying to accomplish — a short sentence is enough. A tool call whose message content is empty is a protocol violation. If a previous tool result did not match what you expected, do not call the tool again the same way — re-read the last result first.""",
}


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _ok_response(payload: dict):
    return _FakeResponse(json.dumps(payload).encode("utf-8"))


#: Per-registry exemption for specs that never render in the nudge and
#: therefore never carry a ``short_description``. The v2 loop registry
#: and the review registry (bound by the pipeline agent) offer the
#: in-memory ``compact`` tool alongside their nudge-rendering specs;
#: the tool itself is exempt like the chat registry's extras.
SHORT_DESCRIPTION_EXEMPT = {
    ("v2", "compact"),
    ("review", "compact"),
}


class ShortDescriptionGuardTest(unittest.TestCase):
    def test_every_registry_spec_has_a_short_description(self):
        for label, specs in NUDGE_REGISTRIES.items():
            for spec in specs:
                name = spec["function"]["name"]
                if (label, name) in SHORT_DESCRIPTION_EXEMPT:
                    continue
                with self.subTest(registry=label, tool=name):
                    self.assertIn("short_description", spec)
                    self.assertTrue(spec["short_description"].strip())

    def test_exempt_specs_do_not_render_in_the_nudge(self):
        # The exemption is only valid while the spec stays out of the
        # rendered nudge: adding a short_description (or any nudge
        # rendering) would make the exemption stale.
        rendered = {label: tool_precedence_nudge(
            specs, supported_languages_text())
            for label, specs in NUDGE_REGISTRIES.items()}
        for label, name in SHORT_DESCRIPTION_EXEMPT:
            with self.subTest(registry=label, tool=name):
                self.assertNotIn(name, rendered[label])

    def test_core_and_readonly_code_spec_sets_are_covered(self):
        for label, specs in [("core", CORE_TOOL_SPECS),
                             ("readonly-code", READONLY_CODE_TOOL_SPECS)]:
            for spec in specs:
                with self.subTest(set=label,
                                  tool=spec["function"]["name"]):
                    self.assertIn("short_description", spec)


class ApiPayloadLeakTest(unittest.TestCase):
    """Build one live payload per API boundary; no internal keys leak."""

    def _assert_no_internal_keys(self, payload_tools):
        self.assertTrue(payload_tools)
        for tool in payload_tools:
            self.assertEqual(set(tool), {"type", "function"})
            for key in INTERNAL_SPEC_KEYS:
                self.assertNotIn(key, tool)

    def test_shared_api_client_payload_is_derived(self):
        from shared import api_client
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            return_value=_ok_response(
                {"choices": [{"message": {"content": "ok"}}]}),
        ) as urlopen:
            api_client.chat("http://fake/v1", "key", "model",
                            [{"role": "user", "content": "hi"}],
                            tools=CHAT_TOOLS)
        body = json.loads(urlopen.call_args[0][0].data.decode("utf-8"))
        self._assert_no_internal_keys(body["tools"])

    def test_v1_api_payload_is_derived(self):
        import ralph.api as v1_api
        with mock.patch.object(
            v1_api.urllib.request, "urlopen",
            return_value=_ok_response(
                {"choices": [{"message": {"content": "ok"}}]}),
        ) as urlopen:
            v1_api.chat("http://fake/v1", "key", "model",
                        [{"role": "user", "content": "hi"}])
        body = json.loads(urlopen.call_args[0][0].data.decode("utf-8"))
        self._assert_no_internal_keys(body["tools"])


class NudgeSnapshotTest(unittest.TestCase):
    def test_nudge_matches_pre_migration_snapshot(self):
        languages = supported_languages_text()
        for label, specs in REGISTRIES.items():
            with self.subTest(registry=label):
                self.assertEqual(
                    tool_precedence_nudge(specs, languages),
                    EXPECTED_NUDGES[label],
                )


if __name__ == "__main__":
    unittest.main()
