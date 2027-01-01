"""Derive the mypy scope for the events-log contract guardrail.

The scope is the contract module plus every module under the given root
that is *coupled* to the contract — i.e. imports it directly
(``from events_log.contract import ...``,
``from ralphman.events_log import contract``) or imports
``events_log.contract`` as a module attribute (``from events_log import
contract``, including with ``as`` aliases). Coupling is decided with an
``ast`` walk over each file, never regex, so import aliases and
function-local imports are handled uniformly.

``ralphman/tests/`` is out of scope by design: the guardrail exists to
protect the production message shape, and test modules exercise the
contract through the production code rather than needing their own
static typing. The skip set is explicit here so that decision is
visible and deliberate, not an accident of directory layout.

Factored out of ``test_mypy_contract_guardrail.py`` so the scan can be
unit-tested directly against a temp tree: a fixture importer must show
up in the derived scope, which is the anti-drift property — a new
producer or consumer can never silently escape mypy coverage.
"""

import ast
from pathlib import Path

#: Directories under the scan root that never contain production code.
SKIP_DIRS = frozenset({"tests", "dist", ".venv", ".mypy_cache", "__pycache__"})

#: The contract module itself, always in scope.
CONTRACT_RELPATH = "events_log/contract.py"


def _root_name(node: ast.AST) -> str | None:
    """Return the first dotted segment of an import node's module, if any."""
    if isinstance(node, ast.Import):
        return node.name.split(".")[0] if node.name else None
    if isinstance(node, ast.ImportFrom) and node.module:
        return node.module.split(".")[0]
    return None


def _imports_contract(tree: ast.AST) -> bool:
    """True if any import statement in *tree* binds the contract module.

    Handles the repo's dual-import patterns: ``from events_log import
    contract`` (optionally ``as`` aliased), ``from events_log.contract
    import X``, and the same under the ``ralphman.`` prefix.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(
                a.name == "events_log.contract" or a.name == "ralphman.events_log.contract"
                for a in node.names
            ):
                return True
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module in ("events_log.contract", "ralphman.events_log.contract"):
                return True
            if node.module in ("events_log", "ralphman.events_log"):
                if any(a.name == "contract" for a in node.names):
                    return True
    return False


def scan_contract_couplings(root: Path, skip_dirs: frozenset[str] = frozenset()) -> list[str]:
    """Return repo-relative paths (posix separators) coupled to the contract.

    *root* is the directory walked (typically ``ralphman/``); each result
    is relative to *root*. Directories named in *skip_dirs* (plus the
    defaults in :data:`SKIP_DIRS`) are never walked. Parse failures are
    skipped: a module that does not parse cannot be shown to import the
    contract.
    """
    skip = SKIP_DIRS | frozenset(skip_dirs)
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if any(part in skip for part in rel.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        if _imports_contract(tree):
            found.append(rel.as_posix())
    return found


def derive_scope(root: Path) -> list[str]:
    """Full mypy scope as repo-relative paths: the contract module plus
    every coupled module found by :func:`scan_contract_couplings`."""
    scope = [CONTRACT_RELPATH]
    scope.extend(rel for rel in scan_contract_couplings(root) if rel != CONTRACT_RELPATH)
    return scope
