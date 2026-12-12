# Goal 71: Shell detection order — POSIX → PowerShell → CMD

The loop's shell detection (`tools/run_command.py::detect_shell`)
currently tries Git Bash on Windows and falls back to cmd.exe. This
goal inserts PowerShell between them and adds the PowerShell
invocation path.

## What to do

### 1. Update `detect_shell()` in `tools/run_command.py`

Change the Windows detection order to:

1. Git Bash (existing candidates — keep as-is)
2. PowerShell: check `shutil.which("pwsh")` then `shutil.which("powershell")`
3. cmd.exe (existing fallback — keep as-is)

When PowerShell is found, return `(shell_path, "powershell", shell_path)`.

### 2. Update `shell_argv()` in `tools/run_command.py`

Add a PowerShell invocation branch:

```python
def shell_argv(shell: list[str], kind: str, command: str) -> list[str]:
    if kind == "cmd":
        return [*shell, "/d", "/s", "/c", command]
    if kind == "powershell":
        return [*shell, "-NoProfile", "-NonInteractive", "-Command", command]
    return [*shell, "-c", command]
```

`-NoProfile` skips the user's profile (faster, avoids side effects).
`-NonInteractive` prevents prompts. `-Command` runs the command string.

### 3. Update `RALPH_SHELL` override classification

The current override logic classifies as `"cmd"` or `"posix"` only.
Add PowerShell classification:

```python
name = Path(executable).name.lower()
if name.startswith("cmd"):
    kind = "cmd"
elif "pwsh" in name or "powershell" in name:
    kind = "powershell"
else:
    kind = "posix"
```

### 4. Update any code that checks `shell_kind`

Search for all places that compare `shell_kind` to `"posix"` or
`"cmd"` and ensure `"powershell"` is handled. Key locations:

- `tools/run_command.py` — `shell_argv()` (done in step 2)
- `ralphman/loop/steps.py` — passes `shell_kind` to `run_command`
- Any test that mocks or asserts on `shell_kind`

The `run_command` function itself doesn't branch on `shell_kind`
beyond passing it to `shell_argv`, so the main change is in
`shell_argv`.

### 5. Update README

Update the `RALPH_SHELL` documentation to mention that PowerShell
is now auto-detected on Windows (between Git Bash and cmd.exe).

### 6. Tests

- Test that `detect_shell()` on Windows finds PowerShell when Git
  Bash is absent (mock the filesystem).
- Test that `shell_argv` with `kind="powershell"` produces the
  correct argv (`-NoProfile -NonInteractive -Command`).
- Test that `RALPH_SHELL=pwsh` classifies as `"powershell"`.
- Test that `RALPH_SHELL=powershell` classifies as `"powershell"`.
- Test that existing posix and cmd behavior is unchanged.

## Constraints

- Do not change the detection order on non-Windows platforms
  (Linux/Mac stay bash → /bin/sh).
- Do not change the model-facing API.
- Do not add entries to the file-size allowlist.
- No new Python file may exceed 500 lines (AGENTS.md).
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.