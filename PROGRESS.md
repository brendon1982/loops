# Progress — Goal 71: Shell detection order (POSIX → PowerShell → CMD)

## Status: COMPLETE

## Changes

- `tools/run_command.py`
  - `detect_shell()`: Windows order is now Git Bash → PowerShell
    (`shutil.which("pwsh")` then `shutil.which("powershell")`) → cmd.exe.
    PowerShell returns `(shell_path, "powershell", "PowerShell")`.
    Non-Windows detection unchanged (bash → /bin/sh).
  - `shell_argv()`: added `kind == "powershell"` branch producing
    `[*shell, "-NoProfile", "-NonInteractive", "-Command", command]`.
  - `RALPH_SHELL` override classification: `cmd*` → "cmd",
    names containing `pwsh`/`powershell` → "powershell", else "posix".
- `tools/test_tools_run_command.py`: added tests for powershell argv,
  `RALPH_SHELL=pwsh`/`powershell` classification, Windows detection of
  PowerShell when Git Bash is absent (mocked), cmd fallback, Git Bash
  preference, and unchanged posix/cmd behavior.
- `README.md`: documented the Windows auto-detection order
  (Git Bash → PowerShell → cmd.exe) in the Configuration section.

## Verification

- `python -m unittest tools.test_tools_run_command -v` — 14 tests OK.
- `python run_tests.py` — VERDICT: PASS (140 modules, 1838 tests, 0
  failures; JS 18 files, 0 failed).
- File sizes: run_command.py 221 lines, test file 156 lines (< 500).