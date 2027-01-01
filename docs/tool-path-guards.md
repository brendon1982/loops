# Tool path guards — which tools may touch which filesystem paths

Every tool the model can call is dispatched through
`tools/core/dispatch.py::make_execute_tool` (loop v2:
`tools/feature_board/loop_registry_v2.py`; chat engine:
`src/ralphman/chat_engine/tools_fn.py`; subagent host:
`tools/core/host_dispatch.py`). This doc is the audit record: one row
per tool whose arguments can name a filesystem path, the exact guard
each applies, and the intended policy. The policy is
**workspace-only**, with exactly one **named exempt root** (the browser
artifact directory, `read_image` only). Anything not listed here takes
ids, not paths, or does not touch the filesystem.

## The workspace guard

Ten file/code tools enforce the policy with the same three-step idiom
(siblings of `tools/file_tools/read_file.py`):

```python
target = (workspace / path).resolve()
try:
    target.relative_to(workspace.resolve())
except ValueError:
    return f"error: path escapes the workspace: {path}"
```

- `(workspace / path)` — an absolute `path` argument wins over the
  workspace (pathlib join semantics), so an absolute path is *rejected
  by the guard* unless it happens to be inside the workspace. There is
  no "absolute paths allowed" back door.
- `.resolve()` on both sides normalises symlinks and `..` before the
  containment check, so traversal forms cannot slip past.
- The error message deliberately does not echo anything about the
  rejected path beyond what the caller sent.

## The exempt root (`read_image` only)

`tools/file_tools/read_image.py` adds one exemption on top of the workspace
guard: the browser automation artifact directory returned by
`src/ralphman/shared/browser_paths.browser_artifact_base()`
(`<OS temp dir>/browser-artifacts`). Rationale: `browser_screenshot`
writes screenshots there, and the agent must be able to
`read_image` the path it just received. The exemption list comes from
the shared resolver (`_extra_image_roots()`), so it can never drift
from where screenshots actually land; resolution failure degrades to
"no exemption" and logs at debug. This is the **only** exempt root in
the system.

## Audit table

Guard column: **WS** = the workspace `relative_to` guard above;
**WS+exempt** = guard plus the browser artifact root; **name-only** =
the argument is not a path; **deliberate** = no guard, by design.

| Tool | Path argument(s) | Guard | Exempt roots | Policy | Negative test |
|---|---|---|---|---|---|
| `read_file` | `path` | WS | — | workspace-only | `tools/file_tools/test_tools_read_file.py::test_path_escape_rejected` |
| `write_file` | `path` | WS | — | workspace-only | `tools/file_tools/test_tools_write_file.py::test_path_escape_rejected` |
| `edit_file` | `path` | WS | — | workspace-only | `tools/file_tools/test_tools_edit_file.py::test_path_escape_rejected` |
| `search_file` | `path` | WS | — | workspace-only | `tools/file_tools/test_search_file.py::test_path_escaping_workspace_is_rejected` |
| `code_outline` | `path` | WS | — | workspace-only | `tests/code_tools/test_code_tools_outline.py::test_path_escape_rejected` |
| `code_symbol_at` | `path` | WS | — | workspace-only | `tests/code_tools/test_code_tools_symbol_at.py::test_path_escape_rejected` |
| `code_search_def` | optional `path` | WS | — | workspace-only | `tests/code_tools/test_code_tools_search_def.py::test_path_escaping_workspace_rejected` |
| `code_search_node` | optional `path` | WS | — | workspace-only | `tests/code_tools/test_code_tools_search_node.py::test_path_escapes_workspace` |
| `code_edit_node` | `path` | WS | — | workspace-only | `tests/code_tools/test_code_tools_edit_node.py::PathErrorTests::test_path_escaping_workspace_rejected` |
| `code_wrap_node` | `path` | WS | — | workspace-only | `tests/code_tools/test_code_tools_wrap_node.py::test_path_escape_rejected` |
| `read_image` | `path` | WS+exempt | browser artifact dir | workspace + `browser_artifact_base()` | `tools/file_tools/test_tools_read_image.py::test_path_escape_rejected` (+ `BrowserArtifactExemptionTests` for both sides of the exemption) |
| `read_skill` | `name` (skill folder name) | name-only | — | a skill name is a single folder name, never a path; `shared.skills.is_safe_skill_name` rejects separators, `..`, absolute forms, drive letters before resolution | `tools/file_tools/test_read_skill.py::test_traversal_name_returns_error_string` |
| `set_workspace_scope` | absolute directory `path` | none (intended) | — | **deliberate**: this tool *changes* the chat's scope root; constraining the new root to the old one would make the tool useless. Validation is existence/directory-ness only. See "Deliberate non-changes" below. | `tools/chat_support/test_chat_scope.py` (`test_relative_path_rejected`, `test_nonexistent_path_rejected`, `test_file_not_directory_rejected`) |
| `run_command` | `command` (shell text) | none (intended) | — | **deliberate**: shell access is unconstrained by design; the workspace is used as `cwd`, not as a sandbox. The OS process model, not a path guard, is the boundary. | n/a — no path argument exists |
| board tools (`goal_*`, `feature_*`, `board_query`, `board_search`, `board_insight`, `*_watch`) | ids (`goal_id`, `feature_id`, …) | n/a | — | ids, not paths. The board DB itself is resolved server-side (`resolve_board_path`); see "Deliberate non-changes". | n/a — no path argument exists |
| `subagent_spawn` / `subagent_report` / `subagent_transcript` | `brief`, `label`, `run_id`, … | n/a | — | text and ids, not paths. The spawned run's file tools still get the workspace guard from dispatch. | n/a — no path argument exists |
| `progress_update`, `compact`, `nudge`, `chat_rename`, `goal_comment`, `goal_tag`, `goal_link`, `feature_link` | text / ids / offsets | n/a | — | no filesystem path argument exists | n/a |
| browser tools (`browser_navigate`, `browser_click`, `browser_type`, `browser_press_key`, `browser_evaluate`, `browser_screenshot`) | `url`, `selector`, `text`, `key`, `expression` | n/a | — | no path argument. `browser_screenshot` *writes* under the artifact root via the server-side capture path (`src/ralphman/shared/browser_paths`), which is why `read_image` exempts that root. | n/a |

### Non-tool modules with path arguments (not model-callable)

Not audited as tools — no registry offers a spec — but noted so the
audit is complete: `tools/semgrep_run.py` and `tools/support/verify_log_exporter.py` (gate
wrappers anchored to the checkout root), `tools/sqlite_conn.py` and
`tools/support/db_template.py` (connection/test plumbing), and
`tools/support/check_registry_drift.py` (CLI). These never appear in a tool
spec; the model cannot pass them paths.

## Deliberate non-changes (audit findings recorded, not fixed)

1. **`board_path` dispatch kwarg is host-supplied, not model-supplied.**
   `resolve_board_path` (`tools/feature_board/board_support.py`) joins a relative
   `board_path` onto the workspace and accepts absolute paths as-is —
   but the kwarg is never taken from the model's arguments: the chat
   engine injects `paths.BOARD_DB_FILE`
   (`src/ralphman/chat_engine/tools_fn.py::_server_board_path`), the loop
   scheduler injects the same (`src/ralphman/scheduler_service/
   loop_runner.py::_build_loop_settings`), and the field defaults to
   `None`. No tool schema exposes it. A guard here would guard against
   the host, not the model — recorded, not changed.

2. **`set_workspace_scope` intentionally accepts any absolute
   directory.** Its whole purpose is to move the chat's file scope to a
   different workspace directory; a workspace guard would be
   self-defeating. Its docstring already states "Path validation here
   is existence/directory-ness only, not a security sandbox." The
   trust boundary is the chat UI (the user decides what to scope), not
   the tool. Recorded, not changed.

3. **`run_command` is unconstrained on purpose.** The workspace is the
   subprocess `cwd`, nothing more. A path guard would be unenforceable
   against shell text (`cat ../secret` parses as one opaque command),
   and the product decision is that shell access is not sandboxed at
   the path level. Recorded, not changed.

4. **The `board_query` `db` parameter is an enum-like selector
   (`board` or `goal:<goal_id>`), resolved server-side** to store-owned
   paths; it never names an arbitrary path. Recorded as compliant.

## Fixed during the audit (small obvious gaps)

- `tools/file_tools/edit_file.py` and `tools/code_tools/code_wrap_node.py` had the workspace
  guard but no negative test pinning it (every sibling had one). The
  guard code was already correct; `test_path_escape_rejected` tests
  were added to `tools/file_tools/test_tools_edit_file.py` and
  `tests/code_tools/test_code_tools_wrap_node.py`. No behaviour change.

## Recommendations

- **Generalising the exemption**: if a second read tool ever needs an
  exempt root (e.g. a log directory), extract the `read_image`
  pattern — a resolver-backed `_extra_roots()` consulted on `ValueError`
  — into a shared helper (e.g. `src/ralphman/shared/path_guards.py`) rather than
  copying the block. Do not refactor the other tools' guards now:
  their behaviour is correct as-is, and the exemption concept has
  exactly one user today.
- **Guard idiom consistency**: ten tools hand-roll the same four lines.
  A shared `resolve_within_workspace(workspace, path) -> Path | None`
  helper would remove the duplication, but that is a mechanical
  refactor with ten call sites — worth doing on its own goal, not as
  part of this audit.