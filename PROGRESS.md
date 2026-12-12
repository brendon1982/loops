# Progress

## Done (goal 73 complete)

- Tree-sitter shell intent parsing implemented for posix (bash) and
  powershell; cmd.exe keeps the text-based parser.
- `tools/intent/shell_parser.py` (new, 326 lines): parses via
  `tools.code.ts_adapter.parse_source`, walks the CST into
  `(tokens, redirect_target)` segments; ERROR/MISSING -> `None`.
- `tools/intent/shell.py` (406 lines): `shell_intent(command,
  shell_kind="cmd")` dispatches posix/powershell to `_ts_intent`
  (Tree-sitter), cmd to the text parser. ImportError -> text fallback.
- `shell_kind` threaded through: `signature.py` (`intent_signature`,
  `operation_key`), `shared/duplicates.py::command_key`,
  `ralph/duplicates.py::command_key`, `ralphman/loop/steps.py`
  (`state.shell_kind`), `ralphman/chat_engine/turn.py`,
  `ralph/iteration.py`.

## Fixes this iteration

- Pipeline keying (goal requirement): `_classify_shell` now keys
  `grep hello` / `grep world` on the pattern when no path argument
  exists -> `read:foo.txt+read:hello` vs `read:foo.txt+read:world`.
- bash `string` nodes (double-quoted args) are unquoted and kept as
  tokens, so `python -c "...data.jsonl..."` keys on `read:data.jsonl`
  under posix (matches cmd behaviour; slice-collapse test passes).
- PowerShell redirection subtrees excluded from command tokens.
- `ls tests` now keys `read:tests` under both parsers (was
  `read:ls`); updated two expectations in `tools/test_intent.py`
  (behaviour change, tests not deleted) and added explicit tests for
  `ls` / `ls tests`.
- `cd C:/x` alone keys `other:cd C:/x` under posix (single segment,
  no cd-stripping) — accepted as-is.

## Tests

- New `tools/test_shell_parser.py` (25 tests): pipeline both-segment
  keying, differing tails, repeated-pipeline stability, powershell
  pipelines, chains, ERROR-node prefix fallback, redirects, heredocs,
  inline scripts, cmd fallback preservation, `command_key` with
  shell_kind.
- Full suite green: tools 582, tests 295, shared 65, ralphman 106,
  intent+shell_parser 80.
- tmp_* scratch files deleted.
