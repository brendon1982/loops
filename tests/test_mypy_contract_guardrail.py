"""Guardrail: mypy must pass over the events-log contract and its couplings.

Scope
-----
Running mypy over the whole repo is not viable: legacy modules use
dual-import patterns and mixin bases that mypy cannot resolve without
``--follow-imports=skip`` (a full-repo run reports hundreds of pre-existing
errors in unrelated files). So the scope is deliberately narrow:

* ``ralphman/events_log/contract.py`` — the single source of truth for the
  durable queue's message shape (goal 91), and
* every producer/consumer module that imports it (the files that must
  agree with the contract).

The check runs with ``--follow-imports=skip --ignore-missing-imports`` so
only the scoped files are type-checked; imports of third-party or
untyped modules are ignored rather than exploding the error count.

mypy is a declared project dependency (``requirements.txt``). If it is
not installed, this test HARD-FAILS — it is NOT a graceful-skip case.
A checkout without ``pip install -r requirements.txt`` is already
unsupported (e.g. tree-sitter), so a missing mypy is a setup error that
must be surfaced, not silently skipped.
"""

import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RALPHMAN_DIR = REPO_ROOT / "ralphman"

# The contract module plus every producer/consumer coupled to it.
SCOPED_FILES = [
    "events_log/contract.py",
    "board_api/_common.py",
    "coordinator/publishing.py",
    "scheduler_publish.py",
    "chat_classifier.py",
    "chat_consumer.py",
    "pipeline_consumer.py",
    "watch_dispatcher/core.py",
]

MYPY_INSTALL_HINT = (
    "mypy is a declared project dependency but is not installed. "
    "Fix: pip install -r requirements.txt"
)


class MypyContractGuardrailTests(unittest.TestCase):
    def test_mypy_is_installed(self):
        """mypy must be present; absence is a setup error, not a skip."""
        if importlib.util.find_spec("mypy") is None:
            self.fail(MYPY_INSTALL_HINT)

    def test_mypy_passes_over_contract_and_coupled_modules(self):
        if importlib.util.find_spec("mypy") is None:
            self.fail(MYPY_INSTALL_HINT)

        targets = [str(RALPHMAN_DIR / rel) for rel in SCOPED_FILES]
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "mypy",
                "--follow-imports=skip",
                "--ignore-missing-imports",
                *targets,
            ],
            capture_output=True,
            text=True,
            cwd=str(RALPHMAN_DIR),
        )
        if result.returncode != 0:
            output = (result.stdout or "") + (result.stderr or "")
            self.fail(
                "mypy found type errors in the events-log contract or its "
                "coupled producers/consumers:\n" + output
            )


if __name__ == "__main__":
    unittest.main()
