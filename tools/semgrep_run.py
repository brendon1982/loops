#!/usr/bin/env python3
"""Run the repo's semgrep rules and report findings.

Semgrep's ``python -m semgrep`` entry point was removed in 1.38.0
(it now exits with a deprecation notice), and on this machine the
``semgrep`` console script is not on PATH. This thin wrapper calls
the package's real CLI entry point in-process, so the gate works
everywhere the test runner works:

    python tools/semgrep_run.py            # scan the repo with local rules
    python tools/semgrep_run.py --test     # verify rules against fixtures

Exit code 0 means no findings (or all rule tests passed); non-zero
means findings or a rule-test failure, so it can serve as a gate.
"""

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ``scan_root`` (repo root, stdlib-only) owns the scan-root precedence
# rule; import it by file location from the repo root (this script is
# stdlib-only by design, so the repo package must not be a dependency
# at scan time), and load it without touching sys.path.
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "scan_root", os.path.join(ROOT, "scan_root.py"))
scan_root = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan_root)

#: Local rule set (each rule file documents its convention). Always
#: loaded from the checkout this wrapper lives in, never from the scan
#: root: the rules are part of the gate itself.
RULES_DIR = os.path.join(ROOT, ".semgrep", "rules")

#: Fixture tree the rule tests run against (same reasoning as RULES_DIR).
FIXTURES_DIR = os.path.join(ROOT, ".semgrep", "tests")

#: Files allowed to keep grandfathered rule violations. Each allowlist
#: lists one repo-relative path per line, sorted; entries may be
#: deleted (the list only shrinks) but never added to.
ALLOWLISTS = {
    "no-sys-path-mutation": os.path.join(
        ROOT, ".semgrep", "allowlist-sys-path.txt"),
}


def load_allowlist(rule_id):
    """Repo-relative paths allowed to keep violating *rule_id*.

    Returns None when the rule has no allowlist (all its findings are
    gate failures). A missing allowlist file for a rule that declares
    one is an error, not a silent empty list: the allowlist must exist
    or the rule would flag every grandfathered file.
    """
    path = ALLOWLISTS.get(rule_id)
    if path is None:
        return None
    with open(path, encoding="utf-8") as fh:
        return {line.strip().replace("\\\\", "/")
                for line in fh if line.strip()}


def filter_allowlisted(raw, scan_root):
    """Drop allowlisted findings from semgrep's JSON output.

    Semgrep cannot diff, so grandfathered files keep matching forever;
    the allowlist (see ALLOWLISTS) is what keeps them from failing the
    gate. Findings whose file is not on the allowlist pass through
    untouched. The raw JSON is returned unchanged; only the results
    list is rewritten.
    """
    import json
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return raw
    results = data.get("results")
    if not results:
        return raw
    # Match semgrep-reported paths (absolute, or relative to cwd) to
    # the allowlist's repo-relative entries, case-insensitively on
    # Windows via normcase.
    norm_root = os.path.normcase(os.path.abspath(scan_root))

    def _rel(path):
        norm = os.path.normcase(os.path.abspath(path))
        if norm.startswith(norm_root):
            return norm[len(norm_root):].lstrip(os.sep).replace("\\", "/")
        return norm.replace("\\", "/")

    kept = []
    for r in results:
        allowed = load_allowlist(r.get("check_id", "").split(".")[-1])
        if allowed is not None and _rel(r.get("path", "")) in allowed:
            continue
        kept.append(r)
    data["results"] = kept
    return json.dumps(data)


def resolve_scan_root() -> str:
    """The tree the repo scan walks: ``RALPH_SCAN_ROOT`` when it names an
    existing directory, else ``RALPH_SOURCE_ROOT``, else the checkout.

    The precedence rule is owned by the stdlib-only ``scan_root`` module
    (repo root), shared with the parallel test runner; this wrapper
    imports it directly because it deliberately runs its child with
    workspace paths stripped from ``sys.path``, so it must never depend
    on the repo package being importable.
    """
    return scan_root.resolve_scan_root(ROOT)


def run_semgrep(argv):
    """Invoke semgrep's CLI entry point in-process; return its exit code."""
    from semgrep.console_scripts.entrypoint import main
    old_argv = sys.argv
    sys.argv = ["semgrep"] + argv
    try:
        main()
    except SystemExit as exc:
        code = exc.code
        return 0 if code is None else int(code)
    finally:
        sys.argv = old_argv
    return 0


def build_scan_args(extra, scan_root=None):
    """Semgrep argv for the repo scan. *scan_root* (default: the
    resolved scan root) is the tree walked; the rule config always
    comes from the checkout's ``.semgrep/rules``.
    """
    return (["scan",
             "--config", RULES_DIR,
             "--metrics=off",
             "--quiet",
             scan_root or resolve_scan_root()] + extra)



def format_findings(raw, scan_root=None):
    """Turn semgrep's JSON output into a short, readable report.

    The raw JSON includes the full scanned-file list and timing
    telemetry, which drowns the findings when printed on a gate
    failure. This keeps one block per finding: rule, file, line, and
    the offending source line.
    """
    import json
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return raw or ""
    results = data.get("results", [])
    if not results:
        return ""
    # Findings are reported relative to the scanned tree (which is the
    # scan root, not necessarily this checkout — see resolve_scan_root).
    # Windows paths are case-insensitive and the scan root may reach
    # here in any casing, so strip the prefix case-insensitively
    # (normcase is identity on POSIX, where the comparison stays exact).
    strip_prefix = os.path.normcase(
        os.path.abspath(scan_root or resolve_scan_root())) + os.sep
    lines = ["%d semgrep finding(s):" % len(results)]
    for r in results:
        rule = r.get("check_id", "?").split(".")[-1]
        path = r.get("path", "?")
        norm_path = os.path.normcase(path)
        if norm_path.startswith(strip_prefix):
            path = path[len(strip_prefix):]
        elif norm_path.startswith(os.path.normcase(ROOT + os.sep)):
            path = path[len(ROOT) + 1:]
        start = r.get("start", {}).get("line", "?")
        message = (r.get("extra", {}).get("message", "") or "").strip()
        code = (r.get("extra", {}).get("lines", "") or "").strip()
        lines.append("")
        lines.append("%s  %s:%s" % (rule, path, start))
        if code and code != "requires login":
            lines.append("    %s" % code)
        if message:
            # The rule message is the fix instruction; keep it but
            # wrap to a readable width.
            import textwrap
            lines.extend(textwrap.wrap(message, width=88,
                                       initial_indent="    ",
                                       subsequent_indent="    "))
    return "\n".join(lines)



def build_test_args(extra):
    return (["scan",
             "--config", RULES_DIR,
             "--test", FIXTURES_DIR,
             "--metrics=off",
             "--quiet"] + extra)


def run_semgrep_isolated(argv):
    """Run semgrep in a subprocess with workspace paths off sys.path.

    The repo bootstrap puts ``dist/``, ``dist/tools/`` and friends on
    sys.path (via PYTHONPATH), and ``dist/tools/code/`` then shadows
    the stdlib ``code`` module -- semgrep's dependency ``glom`` imports
    stdlib ``pdb``, which imports stdlib ``code``, and the shadowed
    module breaks the import chain. The subprocess runs from the repo
    root with every workspace-root path stripped so only the real
    stdlib is visible.
    """
    import subprocess
    # Drop sys.path entries that shadow stdlib modules: the repo
    # bootstrap adds dist/, dist/tools/, ... via PYTHONPATH and
    # dist/tools/code shadows the stdlib ``code`` module (glom imports
    # stdlib pdb, which imports code). The shadow can be ANY ``code``
    # directory on sys.path/PYTHONPATH, not only one under this
    # checkout's root, so filter by the shadowing module name rather
    # than by workspace root. PYTHONPATH carries the remaining search
    # path to the child.
    def _shadows_stdlib_code(entry: str) -> bool:
        if not entry:
            return False
        return os.path.isdir(os.path.join(entry, "code"))

    child_path = [p for p in sys.path if not _shadows_stdlib_code(p)]
    env = dict(os.environ)
    existing_pp = [p for p in (os.environ.get("PYTHONPATH") or "").split(os.pathsep) if p]
    seen = set()
    filtered_pp = []
    for p in child_path + existing_pp:
        norm = os.path.normcase(os.path.abspath(p))
        if norm not in seen and not _shadows_stdlib_code(p):
            seen.add(norm)
            filtered_pp.append(p)
    env["PYTHONPATH"] = os.pathsep.join(filtered_pp)
    cmd = [sys.executable, os.path.join(ROOT, "tools", "_semgrep_child.py")] \
        + argv
    return subprocess.call(cmd, cwd=ROOT, env=env)


def run_scan():
    """Scan the repo; print a readable report; return the exit code.

    Runs through the isolated child so the in-process import chain of
    semgrep does not see the repo bootstrap's ``dist/tools`` entry on
    sys.path (see run_semgrep_isolated).

    The JSON report goes to a temp file via semgrep's own
    ``--json-output`` flag (the entry point holds a reference to the
    original stdout, so redirecting sys.stdout does not capture its
    JSON), then is reformatted by ``format_findings`` so a gate
    failure shows the findings, not the telemetry. The exit code is
    derived from the finding count: 0 when clean, 1 when any finding
    exists.
    """
    import json
    import tempfile
    fd, json_path = tempfile.mkstemp(suffix=".json", prefix="semgrep-")
    os.close(fd)
    try:
        scan_root = resolve_scan_root()
        rc = run_semgrep_isolated(
            build_scan_args(["--json-output=" + json_path], scan_root))
        with open(json_path, encoding="utf-8") as fh:
            raw = fh.read()
    finally:
        try:
            os.unlink(json_path)
        except OSError:
            pass
    raw = filter_allowlisted(raw, scan_root)
    report = format_findings(raw, scan_root)
    if report:
        print(report, flush=True)
        return 1
    if rc != 0:
        # Non-zero exit with no findings means semgrep itself errored;
        # surface whatever it printed rather than hiding it.
        print(raw, flush=True)
    return rc



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true",
                        help="run only the rule fixtures through "
                             "semgrep --test")
    parser.add_argument("--scan-only", action="store_true",
                        help="scan the repo without the fixture tests")
    args = parser.parse_args()
    if args.test:
        return run_semgrep_isolated(build_test_args([]))
    if args.scan_only:
        return run_scan()
    # Default: verify the rules against their fixtures first (a broken
    # rule is a silent failure -- it finds nothing and looks clean),
    # then scan the repo. Both must pass.
    test_rc = run_semgrep_isolated(build_test_args([]))
    if test_rc != 0:
        print("rule fixture tests failed; repo scan not run", flush=True)
        return test_rc
    return run_scan()



if __name__ == "__main__":
    sys.exit(main())
