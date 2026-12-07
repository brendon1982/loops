# Progress

## Iteration: implement option 1 from investigations/multi-instance-parameterization.md

### Done
1. **`ralph_feeder.py`** - added `--workspace`, `--goals`, `--instance` CLI
   flags (`parse_args()`), a `configure()` that recomputes all module-level
   path constants, `instance_suffix()` sanitization, `--workspace <root>`
   appended to the `ralph.cmd`/`ralph.sh` invocation, and instance-suffixed
   `loop-<name>.pid` / `settings-<name>.json`. Defaults unchanged.
2. **`ralphman/settings.py`** - added `instance_suffix()` and
   `settings_path()` helpers (load/save already accepted a path).
3. **`ralphman/server.py`** - added `--root` and `--instance` CLI flags,
   `configure()` recomputing goals/runs/goal/progress/pid/log/settings
   paths, feeder launched with `--workspace`/`--instance`, settings
   endpoints use the instance settings file. Defaults unchanged (one
   server per instance still works with zero flags).
4. **Tests** (all passing):
   - `test_ralph_feeder.py`: 6 -> 27 tests (configure, parse_args,
     instance_suffix, loop pid file, load_loop_settings with instance
     settings, run_ralph_loop passing --workspace / cwd / pid lifecycle).
   - `ralphman/tests/test_settings.py`: added InstanceSuffixTest and
     SettingsPathTest (44 total with test_server).
   - `ralphman/tests/test_server.py` (new): configure defaults/root/
     instance, main() flag wiring, feeder_start passing --workspace/
     --instance and writing suffixed pid files, per-instance settings
     isolation.
5. **README.md** - documented the new feeder and server flags.

### Verification
- `python -m unittest discover -s tests` - 22 tests OK
- `python -m unittest test_ralph_feeder` - 27 tests OK
- `python -m unittest ralphman.tests.test_settings ralphman.tests.test_server` - 44 tests OK
- No stray runtime files left behind by tests (verified via git status).

### Notes
- `ralphman/settings.json` shows as modified (maxSteps 50) - pre-existing
  user change, not touched by this work.
- Option 1 scope kept minimal: `ralph.py` and `tools/` unchanged, as the
  investigation recommended.