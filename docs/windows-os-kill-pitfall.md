# The Windows `os.kill` pitfall — liveness probes and Ctrl-C broadcasts

## The rule

**Never call `os.kill(pid, sig)` on Windows for any purpose other than
CTRL events, and never assume signal 0 is a no-op.** On Windows,
`os.kill` is not a POSIX signal dispatcher — it is a two-mode kill
primitive where one mode is invisible and the other is destructive:

- `sig == 0` → `GenerateConsoleCtrlEvent(CTRL_C_EVENT, ...)` — a
  **console Ctrl-C broadcast** to every process attached to the
  caller's console. It does not probe the target pid at all.
- any other `sig` → `TerminateProcess(pid, 1)` — **unconditional
  termination**, ignoring the signal value entirely.

There is no "does this process exist?" mode. A POSIX-shaped liveness
probe (`os.kill(pid, 0)`) silently becomes a Ctrl-C broadcast on
Windows.

## Why this bit us

The browser pool's heal diagnostics classify a dead connection by
probing the driver's pid: `pid_is_alive()` in
`src/ralphman/browser/connhealth.py`. Its first draft ran `os.kill(pid, 0)`
on every platform and fell back to a read-only ctypes `OpenProcess`
probe only on `OSError`. On Windows the `os.kill` call never raised —
it *succeeded* by broadcasting Ctrl-C.

The victim was rarely the target pid. The broadcast reaches every
process on the caller's console, and in this deployment the server,
the loop workers, and every test/agent shell they spawn share one
console. One liveness probe inside a test run took down the running
server — which then logged a graceful "RalphMan shutting down" (the
server's SIGINT handler caught the broadcast) plus a `^C`
KeyboardInterrupt traceback in the launcher log. The signature was
confusing precisely because nothing crashed: a console signal arrived.

Diagnostic tells, in order of usefulness:

1. A graceful shutdown line in `server.log` with **no** internal cause
   logged — the process was told to stop, it did not fail.
2. `^C` / `KeyboardInterrupt` tracebacks in the wrapper's captured
   stdout/stderr (`ralphman-launch.log`).
3. Reproducibility that depends on *where* the code ran: the same test
   passes from a detached window (`Start-Process`, a fresh console)
   and kills the server from the inherited shell. Console
   propagation, not code, is the variable.

## The correct pattern

Platform-branch **before** attempting any signal call, and make the
Windows path read-only by construction:

```python
def pid_is_alive(pid: int) -> bool:
    if sys.platform == "win32":
        return _windows_pid_alive(pid)   # OpenProcess + GetExitCodeProcess
    # POSIX: signal 0 probes existence without sending a signal.
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    ...
```

The Windows probe (`OpenProcess` with `PROCESS_QUERY_LIMITED_INFORMATION`
+ `GetExitCodeProcess`) is read-only and cannot touch any process's
lifecycle. A failed open is reported as "unknown/alive", never as
"dead" — a liveness probe must not claim a kill it cannot confirm.

## Related discipline

- This is the same class of mistake as the process-hygiene rule in the
  loop prompt: never act on a whole class (all processes on a console;
  all processes with an image name) when you meant one specific pid.
  Console Ctrl-C broadcasts are the "whole class" form of `os.kill`.
- Tests that spawn real subprocesses and probe their pids must never
  run through a console shared with a long-lived server. Detach the
  window, or keep the probe read-only on every platform (the fix
  above), or both.
- The launcher wrapper captures stdout/stderr and the exit code to
  `ralphman-launch.log`; a launch line with no matching exit line means
  a hard external kill, while a `^C` traceback means a console signal.
  The two signatures are distinct — check which one you have before
  theorising. (The `ralphman.cmd`/`ralphman.sh` wrappers were removed
  once the control plane became the launch path — first the source-tree
  ones, then the dist ones `build_dist.py` used to emit; the build now
  emits no launcher scripts. The control plane writes its own
  `<instance>-launch.log` in the same evidence format.)