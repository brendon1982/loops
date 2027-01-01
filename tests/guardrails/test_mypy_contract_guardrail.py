"""Guardrail: mypy must pass over the events-log contract and its couplings.

Scope
-----
Running mypy over the whole repo is not viable: legacy modules use
dual-import patterns and mixin bases that mypy cannot resolve without
``--follow-imports=skip`` (a full-repo run reports hundreds of pre-existing
errors in unrelated files). So the scope is deliberately narrow:

* ``ralphman/events_log/contract.py`` — the single source of truth for the
  durable queue's message shape, and
* every producer/consumer module that imports it (the files that must
  agree with the contract).

The scope is **derived, not hand-maintained**: ``mypy_contract_scope``
walks every Python file under ``ralphman/`` and collects the modules
whose AST imports the contract (any dual-import spelling, ``as``
aliases, function-local imports). The contract module is in scope
unconditionally; a new producer or consumer that imports the contract
automatically joins the mypy run, so scope drift cannot ship silently.
Test modules are out of scope by design (stated in the helper's
docstring).

The check runs with ``--follow-imports=skip --ignore-missing-imports`` so
only the scoped files are type-checked; imports of third-party or
untyped modules are ignored rather than exploding the error count.

mypy is a declared dev dependency (``pyproject.toml``
``[project.optional-dependencies].dev``). If it is not installed, this
test HARD-FAILS — it is NOT a graceful-skip case. A dev checkout without
``pip install ".[dev]"`` is already unsupported (the test suite runs the
ruff/semgrep gates), so a missing mypy is a setup error that must be
surfaced, not silently skipped.
"""

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
#: The production package tree lives under the src layout.
RALPHMAN_DIR = REPO_ROOT / "src" / "ralphman"

from ralphman.testing import bootstrap  # noqa: F401
from tests.guardrails.mypy_contract_scope import (  # noqa: E402
    CONTRACT_RELPATH,
    derive_scope,
)

MYPY_INSTALL_HINT = (
    "mypy is a declared project dependency but is not installed. "
    "Fix: pip install \".[dev]\""
)

#: Modules coupled to the contract today, beyond the contract itself.
#: Pinning this in a test (rather than editing a list the guardrail
#: reads) is the drift tripwire: if the scan loses a coupling, this
#: test fails; a genuinely new coupling only ever *adds* files.
EXPECTED_COUPLED_MODULES = {
    "board_api/_common.py",
    "chat_support/chat_classifier.py",
    "consumers/chat.py",
    "coordinator/publish.py",
    "scheduler/publish.py",
    "subagent/queue.py",
    "subagent/worker.py",
    "watch_dispatcher/_common.py",
    "loop/sink_publish.py",
}


class MypyContractGuardrailTests(unittest.TestCase):
    def test_mypy_is_installed(self):
        """mypy must be present; absence is a setup error, not a skip."""
        if importlib.util.find_spec("mypy") is None:
            self.fail(MYPY_INSTALL_HINT)

    def test_derived_scope_covers_current_couplings(self):
        """The scan must still find every module coupled to the contract.

        This is the anti-drift tripwire on the scan itself: the derived
        scope is the contract module plus at least every module coupled
        to it today. New couplings extend the set (mypy then runs over
        them); a lost coupling fails here loudly.
        """
        scope = derive_scope(RALPHMAN_DIR)
        self.assertIn(CONTRACT_RELPATH, scope)
        self.assertLessEqual(
            EXPECTED_COUPLED_MODULES,
            set(scope),
            "the contract-scope scan lost known couplings; the mypy "
            "guardrail would silently skip drifted producers/consumers",
        )

    def test_scan_captures_fixture_importer(self):
        """A fixture module that imports the contract must be derived.

        Proves the anti-drift property directly: a *new* importer —
        the drift the guardrail exists to catch — appears in the scope
        the moment it imports the contract.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "events_log").mkdir()
            (root / CONTRACT_RELPATH).write_text("", encoding="utf-8")
            (root / "new_producer.py").write_text(
                "from events_log import contract as c\n"
                "from ralphman.events_log import contract\n"
                "def go():\n"
                "    from events_log.contract import ContractError\n"
                "    return ContractError, c, contract\n",
                encoding="utf-8",
            )
            (root / "unrelated.py").write_text("import json\n", encoding="utf-8")
            scope = derive_scope(root)
            self.assertIn(CONTRACT_RELPATH, scope)
            self.assertIn("new_producer.py", scope)
            self.assertNotIn("unrelated.py", scope)

    def test_mypy_passes_over_contract_and_coupled_modules(self):
        if importlib.util.find_spec("mypy") is None:
            self.fail(MYPY_INSTALL_HINT)

        targets = [str(RALPHMAN_DIR / rel) for rel in derive_scope(RALPHMAN_DIR)]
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
