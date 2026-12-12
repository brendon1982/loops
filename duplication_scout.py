#!/usr/bin/env python3
"""Duplication scout: fingerprint Python files for duplicated code.

Two passes, both deterministic:

* **cst** — tree-sitter concrete-syntax-tree skeleton hashing. Each
  function/method is reduced to a normalized token skeleton (local
  identifiers renamed positionally; builtins, keywords and operators
  kept; punctuation dropped) and hashed. Identical hashes mean
  structural clones.
* **ast** — stdlib ``ast`` normalized-dump hashing. Docstrings are
  stripped and Name/arg identifiers are renamed positionally before
  ``ast.dump()`` is hashed. Catches semantic near-misses that differ
  only in local naming or surface structure.

Output contract (for humans and agents alike)
---------------------------------------------
By default the script writes into ``investigations/duplication-scout/``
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
  python duplication_scout.py [root] [--min-tokens N] [--min-members N]
  python duplication_scout.py --json
  python duplication_scout.py --out DIR
"""
from __future__ import annotations

import argparse
import ast
import builtins
import hashlib
import json
import keyword
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_OUT = REPO_ROOT / "investigations" / "duplication-scout"

SCHEMA_VERSION = 1
KEYWORDS = frozenset(keyword.kwlist) | {"True", "False", "None"}
BUILTIN_NAMES = frozenset(dir(builtins))
SKIP_PUNCT = frozenset({"(", ")", "[", "]", ":", ",", ""})
MIN_TOKENS_DEFAULT = 8
MIN_MEMBERS_DEFAULT = 2
TOP_IN_SUMMARY = 20


# --------------------------------------------------------------------------
# Pass 1: tree-sitter CST skeleton
# --------------------------------------------------------------------------

def make_parser():
    import tree_sitter_python as tspython
    from tree_sitter import Language, Parser

    return Parser(Language(tspython.language()))


def walk_leaves(node):
    if not node.children:
        yield node
        return
    for child in node.children:
        yield from walk_leaves(child)


def find_functions(node, out):
    if node.type == "function_definition":
        out.append(node)
    for child in node.children:
        find_functions(child, out)


def function_name(node):
    for child in node.children:
        if child.type == "identifier":
            return child.text.decode("utf8", "replace")
    return "<anonymous>"


def skeleton_tokens(node):
    """Normalized token skeleton for one function_definition node."""
    mapping: dict[str, str] = {}
    tokens: list[str] = []
    for leaf in walk_leaves(node):
        if leaf.type == "comment":
            continue
        text = leaf.text.decode("utf8", "replace")
        if leaf.is_named:
            if leaf.type == "identifier":
                if text in KEYWORDS or text in BUILTIN_NAMES:
                    tokens.append(text)
                else:
                    if text not in mapping:
                        mapping[text] = f"v{len(mapping)}"
                    tokens.append(mapping[text])
            elif leaf.type == "string":
                tokens.append("STR")
            elif leaf.type == "number":
                tokens.append("NUM")
            else:
                tokens.append(leaf.type)
        else:
            if text in SKIP_PUNCT:
                continue
            tokens.append(text)
    return tokens


# --------------------------------------------------------------------------
# Pass 2: stdlib ast normalized dump
# --------------------------------------------------------------------------

class _Renamer(ast.NodeTransformer):
    """Rename Name/arg identifiers positionally (first-appearance order)."""

    def __init__(self) -> None:
        self._mapping: dict[str, str] = {}

    def _norm(self, name: str) -> str:
        if name not in self._mapping:
            self._mapping[name] = f"v{len(self._mapping)}"
        return self._mapping[name]

    def visit_Name(self, node: ast.Name) -> ast.Name:
        node.id = self._norm(node.id)
        return node

    def visit_arg(self, node: ast.arg) -> ast.arg:
        node.arg = self._norm(node.arg)
        return node

    def visit_alias(self, node: ast.alias) -> ast.alias:
        if node.asname:
            node.asname = self._norm(node.asname)
        return node


def strip_docstring(node) -> None:
    body = getattr(node, "body", None)
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        node.body = body[1:]


def ast_function_skeleton(func_node) -> str:
    renamer = _Renamer()
    node = renamer.visit(func_node)
    strip_docstring(node)
    # The function's own name is not part of the body's structure; two
    # clones may legitimately differ in it (e.g. handle() vs process()).
    node.name = "<fn>"
    return ast.dump(node, include_attributes=False)


# --------------------------------------------------------------------------
# File collection and grouping
# --------------------------------------------------------------------------

def collect_files(root: Path) -> list[Path]:
    files = []
    for path in sorted(root.rglob("*.py")):
        if any(part in {".git", "__pycache__", ".venv", "node_modules"}
               for part in path.parts):
            continue
        files.append(path)
    return files


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf8")).hexdigest()[:16]


def scan_file_cst(parser, path: Path, rel: str, min_tokens: int):
    """Yield (hash, member_dict) for each function in one file."""
    source = path.read_bytes()
    tree = parser.parse(source)
    funcs = []
    find_functions(tree.root_node, funcs)
    for fn in funcs:
        tokens = skeleton_tokens(fn)
        if len(tokens) < min_tokens:
            continue
        member = {
            "file": rel,
            "func": function_name(fn),
            "start": fn.start_point[0] + 1,
            "end": fn.end_point[0] + 1,
            "tokens": len(tokens),
        }
        yield sha1(" ".join(tokens)), member


def scan_file_ast(path: Path, rel: str):
    """Yield (hash, member_dict) for each function in one file."""
    source = path.read_text(encoding="utf8", errors="replace")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        dump = ast_function_skeleton(node)
        member = {
            "file": rel,
            "func": node.name,
            "start": node.lineno,
            "end": getattr(node, "end_lineno", node.lineno),
            "tokens": None,
        }
        yield sha1(dump), member


def group(findings_iter, pass_name: str, min_members: int):
    buckets: dict[str, list[dict]] = {}
    for h, member in findings_iter:
        buckets.setdefault(h, []).append(member)
    groups = []
    for h, members in buckets.items():
        if len(members) < min_members:
            continue
        groups.append({
            "pass": pass_name,
            "hash": h,
            "members": members,
        })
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
        "# Duplication scout — fingerprint summary",
        "",
        f"- Files scanned: {stats['files']}",
        f"- Parse errors: {stats['parse_errors']}",
        f"- Functions fingerprinted (cst pass): {stats['cst_functions']}",
        f"- Functions fingerprinted (ast pass): {stats['ast_functions']}",
        f"- Duplicate groups (cst): {stats['cst_groups']}",
        f"- Duplicate groups (ast): {stats['ast_groups']}",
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--min-tokens", type=int, default=MIN_TOKENS_DEFAULT)
    ap.add_argument("--min-members", type=int, default=MIN_MEMBERS_DEFAULT)
    ap.add_argument("--out", default=None,
                    help="output directory (default: "
                         "investigations/duplication-scout/)")
    ap.add_argument("--json", action="store_true",
                    help="print the summary JSON to stdout instead of "
                         "writing files")
    ap.add_argument("--fail-on-findings", action="store_true",
                    help="exit non-zero when duplicate groups are found")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    files = collect_files(root)

    parser = make_parser()
    cst_findings = []
    ast_findings = []
    parse_errors = 0
    cst_count = 0
    ast_count = 0

    for path in files:
        rel = str(path.relative_to(root))
        try:
            for h, member in scan_file_cst(parser, path, rel, args.min_tokens):
                cst_findings.append((h, member))
                cst_count += 1
        except Exception:
            parse_errors += 1
        try:
            for h, member in scan_file_ast(path, rel):
                ast_findings.append((h, member))
                ast_count += 1
        except SyntaxError:
            parse_errors += 1
        except Exception:
            pass

    cst_groups = group(iter(cst_findings), "cst", args.min_members)
    ast_groups = group(iter(ast_findings), "ast", args.min_members)

    # Interleave: biggest groups first regardless of pass.
    merged = sorted(cst_groups + ast_groups,
                    key=lambda g: (-len(g["members"]),
                                   -(g["members"][0].get("tokens") or 0)))

    stats = {
        "files": len(files),
        "parse_errors": parse_errors,
        "cst_functions": cst_count,
        "ast_functions": ast_count,
        "cst_groups": len(cst_groups),
        "ast_groups": len(ast_groups),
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
