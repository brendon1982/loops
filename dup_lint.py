#!/usr/bin/env python3
"""Duplication lint: fingerprint source files for duplicated code.

Two passes per language, both deterministic:

* **cst** — tree-sitter concrete-syntax-tree skeleton hashing. Each
  function/method is reduced to a normalized token skeleton (local
  identifiers renamed positionally; keywords, builtins and operators
  kept; punctuation dropped) and hashed. Identical hashes mean
  structural clones.
* **shape** — a second, coarser normalization. For Python this is a
  stdlib ``ast`` normalized dump (docstrings stripped, names renamed).
  For JavaScript (no stdlib AST) it is a coarse CST shape hash: named
  node types plus literal values, with identifiers dropped. Catches
  near-misses that differ only in local naming or surface structure.

Language handlers live in ``dup_lint_langs.py``; adding a language
means adding a handler there, not touching this file.

Output contract (for humans and agents alike)
---------------------------------------------
By default the script writes into ``.dup-lint/`` at the repo root
(gitignored; created on demand):

* ``summary.json``   — stats plus the top groups inline. Read this first.
* ``findings.jsonl`` — one JSON object per duplicate group, ordered by
  size (desc) then hash. Drill down here.
* ``SUMMARY.md``     — human-readable top findings.

Both JSON files carry ``schema_version`` so consumers can detect format
changes. Output is deterministic: the same code always produces the
same hashes and ordering.

With ``--json`` the summary is printed to stdout instead of written to
disk. Exit code is 0 by default (findings are data, not failure);
``--fail-on-findings`` flips that for CI-style use.

Usage:
  python dup_lint.py [root] [--min-tokens N] [--min-members N]

Without a positional root the scan root resolves through
``ralphman.source_root.resolve_scan_root`` (``RALPH_SCAN_ROOT`` ?? the
resolved source checkout), so an active worktree can be scanned
without the linter also walking the checkout copy.
  python dup_lint.py --json
  python dup_lint.py --out DIR
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from dup_lint_langs import LANGUAGES

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_OUT = REPO_ROOT / ".dup-lint"

SCHEMA_VERSION = 2
SKIP_PUNCT = frozenset({"(", ")", "[", "]", ":", ",", ""})
MIN_TOKENS_DEFAULT = 8
MIN_MEMBERS_DEFAULT = 2
TOP_IN_SUMMARY = 20
EXCLUDED_DIRS = {".git", "__pycache__", ".venv", "node_modules", "vendor"}


# --------------------------------------------------------------------------
# Shared CST helpers
# --------------------------------------------------------------------------

def walk_leaves(node):
    if not node.children:
        yield node
        return
    for child in node.children:
        yield from walk_leaves(child)


def skeleton_tokens(node, keywords, builtins_set):
    """Normalized token skeleton: rename locals, keep keywords/operators."""
    mapping: dict[str, str] = {}
    tokens: list[str] = []
    for leaf in walk_leaves(node):
        if leaf.type == "comment":
            continue
        text = leaf.text.decode("utf8", "replace")
        if leaf.is_named:
            if leaf.type == "identifier":
                if text in keywords or text in builtins_set:
                    tokens.append(text)
                else:
                    if text not in mapping:
                        mapping[text] = f"v{len(mapping)}"
                    tokens.append(mapping[text])
            elif leaf.type in ("string", "number"):
                tokens.append("STR" if leaf.type == "string" else "NUM")
            else:
                tokens.append(leaf.type)
        else:
            if text in SKIP_PUNCT:
                continue
            tokens.append(text)
    return tokens


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf8")).hexdigest()[:16]


# --------------------------------------------------------------------------
# File collection and grouping
# --------------------------------------------------------------------------

def collect_files(root: Path) -> list[tuple[Path, str]]:
    """Yield (path, suffix) for every fingerprintable file.

    Vendored/minified third-party code is skipped: it is not ours to
    refactor and its noise would drown the signal.
    """
    out = []
    for path in sorted(root.rglob("*")):
        if any(part in EXCLUDED_DIRS for part in path.parts):
            continue
        if path.suffix in LANGUAGES:
            out.append((path, path.suffix))
    return out


def group(findings_iter, pass_name: str, min_members: int):
    buckets: dict[str, list[dict]] = {}
    for h, member in findings_iter:
        buckets.setdefault(h, []).append(member)
    groups = []
    for h, members in buckets.items():
        if len(members) < min_members:
            continue
        groups.append({"pass": pass_name, "hash": h, "members": members})
    groups.sort(key=lambda g: (-len(g["members"]),
                               -(g["members"][0].get("tokens") or 0)))
    return groups


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------

def build_summary(stats: dict, groups: list[dict]) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "stats": stats,
        "top_groups": groups[:TOP_IN_SUMMARY],
    }


def write_outputs(out_dir: Path, groups: list[dict], stats: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = build_summary(stats, groups)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf8")

    with (out_dir / "findings.jsonl").open("w", encoding="utf8") as fh:
        for g in groups:
            fh.write(json.dumps(g, ensure_ascii=False) + "\n")

    lines = [
        "# Duplication lint — fingerprint summary",
        "",
        f"- Files scanned: {stats['files']}",
        f"- Parse errors: {stats['parse_errors']}",
        f"- Functions fingerprinted: {stats['functions']}",
        f"- Duplicate groups: {stats['groups']}",
        "",
        "## Top findings",
        "",
    ]
    for i, g in enumerate(groups[:40], 1):
        members = g["members"]
        tokens = members[0].get("tokens")
        size = f"{tokens} tokens" if tokens else "n/a"
        lines.append(
            f"### {i}. [{g['pass']}] {len(members)} members, {size} "
            f"(hash {g['hash']})"
        )
        for m in members:
            lines.append(f"- `{m['file']}:{m['start']}-{m['end']}` "
                         f"`{m['func']}()`")
        lines.append("")
    (out_dir / "SUMMARY.md").write_text("\n".join(lines), encoding="utf8")


def resolve_default_root() -> Path:
    """The root dup_lint scans when no positional root is given.

    Resolved through ``ralphman.source_root.resolve_scan_root`` (the
    single scan-root notion: ``RALPH_SCAN_ROOT`` ?? the resolved source
    checkout), so a worktree-mode caller can point the env var at the
    active worktree. Falls back to the checkout root (this file's
    directory) when the repo package is not importable (e.g. dup_lint
    copied standalone) — same tree the ``.`` default walked before.
    """
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    try:
        from ralphman.source_root import resolve_scan_root
    except ImportError:
        import logging
        logging.getLogger(__name__).debug(
            "dup_lint: ralphman package not importable; falling back to "
            "the checkout root as scan root",
            exc_info=True)
        return Path(__file__).resolve().parent
    return Path(resolve_scan_root())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", nargs="?", default=None,
                    help="root to scan (default: the resolved scan root — "
                         "RALPH_SCAN_ROOT ?? the source checkout)")
    ap.add_argument("--min-tokens", type=int, default=MIN_TOKENS_DEFAULT)
    ap.add_argument("--min-members", type=int, default=MIN_MEMBERS_DEFAULT)
    ap.add_argument("--out", default=None,
                    help="output directory (default: .dup-lint/)")
    ap.add_argument("--json", action="store_true",
                    help="print the summary JSON to stdout instead of "
                         "writing files")
    ap.add_argument("--fail-on-findings", action="store_true",
                    help="exit non-zero when duplicate groups are found")
    args = ap.parse_args(argv)

    root = (Path(args.root).resolve() if args.root
            else resolve_default_root().resolve())
    files = collect_files(root)

    parsers = {suffix: handler.make_parser()
               for suffix, handler in LANGUAGES.items()}
    findings: list[tuple[str, str, dict]] = []  # (pass, hash, member)
    parse_errors = 0
    func_count = 0

    for path, suffix in files:
        rel = str(path.relative_to(root))
        handler = LANGUAGES[suffix]
        parser = parsers[suffix]
        try:
            for h, member in handler.scan_cst(parser, path, rel,
                                              args.min_tokens):
                findings.append(("cst", h, member))
                func_count += 1
        except Exception:
            parse_errors += 1
        try:
            for h, member in handler.scan_shape(parser, path, rel,
                                                args.min_tokens):
                findings.append((handler.pass_name, h, member))
                func_count += 1
        except Exception:
            parse_errors += 1

    # Group per (pass, hash) so identical hashes in different passes do
    # not merge, then interleave by size.
    buckets: dict[tuple[str, str], list[dict]] = {}
    for pass_name, h, member in findings:
        buckets.setdefault((pass_name, h), []).append(member)
    merged = []
    for (pass_name, h), members in buckets.items():
        if len(members) < args.min_members:
            continue
        merged.append({"pass": pass_name, "hash": h, "members": members})
    merged.sort(key=lambda g: (-len(g["members"]),
                               -(g["members"][0].get("tokens") or 0)))

    stats = {
        "files": len(files),
        "parse_errors": parse_errors,
        "functions": func_count,
        "groups": len(merged),
    }

    if args.json:
        print(json.dumps(build_summary(stats, merged), indent=2,
                         ensure_ascii=False))
    else:
        out_dir = Path(args.out) if args.out else DEFAULT_OUT
        write_outputs(out_dir, merged, stats)
        print(json.dumps(stats, indent=2))
        print(f"Wrote summary.json, findings.jsonl and SUMMARY.md "
              f"to {out_dir}")

    if args.fail_on_findings and merged:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
