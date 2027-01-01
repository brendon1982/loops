# Skills Mechanism — End-to-End Validation Record

Validation of the skills mechanism (built-in + workspace skill
resolution, the `read_skill` tool, and the presence-gated level-1
listing), run as a **deterministic direct-call suite** —
`tests/guardrails/test_skills_e2e_validation.py` — against scratch workspaces.
Every check passes. No server was booted and the live data dir was
not touched: the goal's guidance prefers direct `build_chat_messages`
/ resolver calls over an HTTP check for determinism, and no
HTTP-level behavior is unique to this mechanism (the listing rides
the same `build_chat_messages` path every chat turn uses, and the
tool rides the same registry dispatch every tool call uses).

**Result: all 6 validation checks passed** (10 tests). Scenario,
evidence, and notes follow. No repository behavior code was changed
by the validation (the new test module + docs only).

## Setup

- Scratch workspaces: two fresh temp dirs per test run (one carries a
  `.skills/goal-drafting/SKILL.md` override marker, one carries
  nothing) — created and torn down per test.
- Interpreter: system Python 3.15 (the bare `python` on PATH
  resolves to `dist/.venv` on this machine — known gotcha).
- Validation module: `tests/guardrails/test_skills_e2e_validation.py`, run
  through the parallel test runner as part of the full suite.

## Checks and results

| # | Check | Result |
|---|---|---|
| 1 | A chat offered board tools receives the level-1 skills listing | PASS — `build_chat_messages` with the full chat registry (and with a minimal board-tool spec set) yields a system message containing the "Skills available" block naming both built-ins; `read_skill` itself is in the offered specs. |
| 2 | `read_skill("goal-drafting")` returns the built-in recipe; `read_skill("working-with-the-board")` returns the playbooks | PASS — both resolve with `[built-in skill: ...]` origin headers; the goal recipe carries the five-part formula and the board skill carries the composition / depends_on / worktree playbooks. |
| 3 | A workspace `.skills/<name>/SKILL.md` override wins and is labelled | PASS — after `set_workspace_scope` to a workspace carrying a `goal-drafting` override, `read_skill` returns the override body with a `[workspace skill: ...]` header, and the level-1 listing labels the line `(workspace)` with the override's description (the built-in description does not also show). |
| 4 | Scope-swap reachability: built-ins survive a scope swap | PASS — after scoping to a different workspace (one with no `.skills/` at all), and with no scope, `read_skill` still resolves the built-ins: skills are server-resolved, immune to the chat's file scope. This is the whole point of the mechanism. |
| 5 | Path-traversal rejection | PASS — `read_skill("../evil")`, `read_skill("C:\\evil")`, `".."`, and `"a/b"` all return `error:` strings from the tool function; the same contract holds through the chat registry's dispatch (`"..\..\secret"` returns an error result, not an exception). |
| 6 | Presence gating: a chat with no board tools offered gets no listing | PASS — `build_chat_messages` with only non-board tool specs, and with no tool specs at all (the classifier path), produces a system message without the "Skills available" block. |
| 7 | Full test suite green after the validation + docs edits | PASS — see below. |

## Notes

1. **Direct calls chosen over a scratch server deliberately.** The
   goal allows a scratch server only if an HTTP-level check is
   genuinely needed. It is not: the listing injection and the tool
   dispatch are exercised end to end through their real production
   entry points (`chat_engine.build_chat_messages`,
   `tools.chat_support.chat_registry.execute_tool`), and the scope swap is
   exercised through its real tool function (`tools.chat_support.chat_scope.
   set_workspace_scope`) — the engine re-reads the chat's scoped root
   as the turn's workspace each turn, so resolving against the scoped
   root is exactly what a scoped turn sees.
2. **Registry isolation re-validated**: the chat registry offers
   `read_skill`; the v2 loop registry never sees it (the
   `chat_rename` / `set_workspace_scope` contract), and the dispatch
   metadata labels the call with the skill name.
3. **No live-data interaction**: the test module installs the
   per-module network and chat-store guards (repo discipline) and
   touches only temp dirs. No server process was spawned, so there
   was nothing to kill.

## Enable/disable pass on a live scratch instance (added after the enable/disable surface landed)

The settings surface (the `skills` map in settings: API, validation,
and the settings-page toggles) landed with its own unit/API coverage;
what it had never seen is a **live scratch instance**. That pass was
run end to end against a real server process, and the workspace
override — implemented earlier but untested in the wild — was included
in it.

**Setup**: scratch instance on a scratch port
(`python src/ralphman/server.py --port <scratch> --data-dir <temp> --root
<scratch workspace> --instance <scratch name>`); the scratch workspace
carried a `.skills/goal-drafting/SKILL.md` override marked with a
scratch-only marker. The live data dir was never touched, and the
server was killed by its recorded PID when the pass ended.

**Checks and results** (over real HTTP against the scratch server, plus
direct resolver calls with the settings the server round-tripped):

| # | Check | Result |
|---|---|---|
| 8 | `GET /api/skills` labels the workspace override | PASS — the `goal-drafting` line carries `origin=workspace` with the override's description; both built-ins also list as built-in. |
| 9 | Disabling through `POST /api/settings` round-trips | PASS — setting `working-with-the-board` to false returned 200 and re-read back as disabled; `GET /api/skills` keeps the skill listed with `enabled=false`, which is what lets the settings UI re-enable it. |
| 10 | A disabled skill vanishes from the level-1 listing and `read_skill` refuses it | PASS — `build_skill_listing` with the live settings omits the disabled skill, and `read_skill_text` raises with the disabled-in-settings error naming the skill. |
| 11 | Re-enabling returns the skill | PASS — flipping the flag back to true restores the skill to the listing, and it resolves again to its built-in content. |
| 12 | Extra: disabling **all** skills drops the listing entirely | PASS — `build_skill_listing` returns None when every skill is disabled, so no "Skills available" block is injected; settings were restored to all-enabled afterward. |

One gotcha worth recording: `read_skill_text` returns a
`(content, origin)` tuple, not a bare string — callers (and any hand-
rolled check) must unpack accordingly.

## Conclusion

The skills mechanism delivers its full contract end to end: the
level-1 listing reaches board-tool chats and no others; both built-in
skills resolve to their real content; a workspace override wins and
is visibly labelled — in a live instance, not only in tests; built-ins
are immune to scope swaps; traversal names are rejected at both the
tool and the dispatch layer; and the enable/disable configuration
disables a skill at both layers (listing omission + resolution
refusal) and re-enables it cleanly. The mechanism is live and
validated.
