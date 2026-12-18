#!/usr/bin/env python3
"""Subprocess entry point for semgrep, used by tools/semgrep_run.py.

Run as a child process with the repo root as cwd and ``tools/``
stripped from sys.path, so the stdlib ``code`` module is not shadowed
by ``tools/code/`` (semgrep's ``glom`` dependency imports stdlib
``pdb``, which needs the real stdlib ``code``). argv is passed
straight through to semgrep's CLI entry point.
"""

import sys


def main():
    from semgrep.console_scripts.entrypoint import main as semgrep_main
    old_argv = sys.argv
    sys.argv = ["semgrep"] + sys.argv[1:]
    try:
        semgrep_main()
    except SystemExit as exc:
        return 0 if exc.code is None else int(exc.code)
    finally:
        sys.argv = old_argv
    return 0


if __name__ == "__main__":
    sys.exit(main())
