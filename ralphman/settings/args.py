#!/usr/bin/env python3
"""CLI-argument builder for the feeder path (ralph_feeder.py -> ralph.cmd).

Split out of the former ``ralphman/settings.py`` monolith. Turns the
settings dict into the CLI flags defined in ``ralph/cli.py``.
"""

from __future__ import annotations


def build_ralph_args(settings: dict) -> list:
    """Build the CLI flag list for ralph.py from a settings dict.

    The flags are appended after ralph.cmd's own flags, and argparse takes
    the last occurrence of a repeated flag, so these override any defaults.
    """
    args = []
    if settings.get("model"):
        args.extend(["--model", str(settings["model"])])
    args.extend(["--base-url", str(settings["baseUrl"])])
    args.extend(["--max-iterations", str(int(settings["maxIterations"]))])
    args.extend(["--max-steps", str(int(settings["maxSteps"]))])
    args.extend(["--progress-steps", str(int(settings["progressSteps"]))])
    args.extend(["--command-timeout", str(settings["commandTimeout"])])
    args.extend(["--max-output", str(int(settings["maxOutput"]))])
    args.extend(["--max-tokens", str(int(settings["maxTokens"]))])
    args.extend(["--context-window", str(int(settings["contextWindow"]))])
    args.extend(["--poll-interval", str(settings["pollInterval"])])
    args.extend(["--kill-grace-timeout", str(settings["killGraceTimeout"])])
    args.extend(["--taskkill-timeout", str(settings["taskkillTimeout"])])
    args.extend(["--max-write-size", str(int(settings["maxWriteSize"]))])
    args.extend(["--max-edit-hunks", str(int(settings["maxEditHunks"]))])
    args.extend(["--search-skip-dirs",
                 ",".join(str(d) for d in settings["searchSkipDirs"])])
    args.extend(["--search-context-lines",
                 str(int(settings["searchContextLines"]))])
    args.extend(["--search-max-matches",
                 str(int(settings["searchMaxMatches"]))])
    args.extend(["--search-line-max-chars",
                 str(int(settings["searchLineMaxChars"]))])
    args.extend(["--code-tools-enabled",
                 "true" if settings["codeToolsEnabled"] else "false"])
    args.extend(["--code-tools-max-file-size",
                 str(int(settings["codeToolsMaxFileSize"]))])
    args.extend(["--code-outline-max-entries",
                 str(int(settings["codeOutlineMaxEntries"]))])
    args.extend(["--code-search-def-max-results",
                 str(int(settings["codeSearchDefMaxResults"]))])
    args.extend(["--code-search-def-max-bytes",
                 str(int(settings["codeSearchDefMaxBytes"]))])
    args.extend(["--code-search-node-max-results",
                 str(int(settings["codeSearchNodeMaxResults"]))])
    args.extend(["--code-tools-dry-run-default",
                 "true" if settings["codeToolsDryRunDefault"] else "false"])
    args.extend(["--code-edit-node-max-replacements",
                 str(int(settings["codeEditNodeMaxReplacements"]))])
    args.extend(["--interval", str(settings["interval"])])
    if settings.get("verbose"):
        args.append("--verbose")
    return args