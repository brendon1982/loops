# Goal 13 — Registry-driven tool-precedence nudge block

## Problem

The loop agent barely uses the Tree-sitter code tools (0.12% of calls
since they were introduced). Root cause: the system prompt the loop
actually receives never mentions them. The prompt resolution chain is:

1. Board DB `loop_config` row (workspace layer) — **wins**, and currently
   says "You have six tools" with no mention of code tools.
2. Global `loopPrompt` setting — mentions code tools, but is shadowed.
3. `shared/prompts.py::DEFAULT_PROMPT` — mentions code tools, shadowed.

The DB row differs from `LEGACY_LOOP_PROMPT`, so the seed logic in
`ralphman/board/cards.py::_seed_loop_config` treats it as user-owned and
never replaces it.

Beyond the loop, tool guidance is duplicated as hardcoded paragraphs in
at least three places, and they drift:

- `shared/prompts.py::DEFAULT_PROMPT` — "Prefer the file tools over
  shell equivalents..." + a code-tools paragraph.
- `ralphman/settings/defaults.py::REVIEW_TOOL_GUIDANCE` — mirrors the
  chat guidance, but references `code_edit_node`, which the review
  registry does NOT register (read-only subset).
- `chatSystemPrompt` default in `ralphman/settings/defaults.py` — same
  paragraphs again.

Static paragraphs drift from what each registry actually offers, and
they can be shadowed by stale stored text (the DB row problem above).

## Solution: one registry-driven nudge block, appended to every prompt

Create a generator that produces a **tool-precedence block** from the
tool specs a registry actually contains, and append it to every system
prompt at build time. The block replaces the hardcoded tool-guidance
paragraphs in all prompts (they are removed, not kept alongside).

The block states an order of precedence:

1. **Code tools** — the most efficient way to work with code (only the
   ones in this registry).
2. **File tools** — the most efficient way to work with files (only the
   ones in this registry).
3. **run_command** — last resort for file work; still the right tool for
   tests, git, builds, and other shell operations.

Because the block is appended at build time from the registry's actual
specs, it is:
- **Accurate**: lists exactly the tools the registry offers.
- **Stale-proof**: appended after the base prompt text, so outdated DB
  rows or settings text cannot hide it.
- **Registry-aware**: review/consolidation get read-only guidance; the
  loop gets full guidance.

## The nudge text

### Full loop registry (v1 loop, v2 loop, chat)

```
Tool precedence — use the most efficient tool for the job:

1. Code tools (Tree-sitter; supports Python, JavaScript, Go) — the most
   efficient way to work with code:
- code_outline: structural map of a file (classes, functions, methods with line ranges)
- code_symbol_at: which definition contains a given line
- code_search_def: find where a symbol is defined by exact name (workspace-wide)
- code_search_node: find code by shape (long functions, bare excepts, TODOs)
- code_edit_node: replace a whole function/class by its handle
- code_wrap_node: wrap a function body in the language's error-handling idiom or add a decorator

2. File tools — the most efficient way to work with files:
- read_file: read a file, optionally by line range, with a byte cap
- write_file: create or append to a file in one call
- edit_file: apply exact-match find/replace hunks to a file
- search_file: find a pattern in a file or directory, with context lines

3. run_command — last resort for file work: use it only when the file and
   code tools cannot do the job. It remains the right tool for tests, git,
   builds, and other shell operations.
```

### Read-only review registry (and consolidation, which reuses it)

Same structure, but:
- Section 1 lists only the four read-only code tools (outline,
  symbol_at, search_def, search_node) — no write tools.
- Section 2 lists only `read_file` and `search_file` — reviewers do not
  modify files, so write_file/edit_file are omitted.
- Section 3 unchanged.

Note: tool names above reflect the post-rename names from goal 15. The
generator must read names from the registry's specs at runtime, so it
produces whatever the registry actually contains — before and after the
rename. Do not hardcode tool names in the generator.

## What to do

### 1. Create the nudge generator

Add to `shared/prompts.py` (or a new `shared/nudge.py` if prompts.py is
getting large):

```python
def tool_precedence_nudge(tool_names: list[str], languages_text: str = "") -> str:
    """Return the tool-precedence block for the tools in ``tool_names``.

    ``tool_names`` is the list of tool names present in the registry.
    ``languages_text`` is the comma-joined language list (e.g. "Python,
    JavaScript, Go") from the language registry; when empty, the code
    tools section omits the language list.

    The block has three sections (code tools, file tools, run_command),
    each listing only the tools present in ``tool_names``. Sections with
    no tools are omitted. run_command is always section 3 when present.
    Returns an empty string when ``tool_names`` contains no code tools,
    no file tools, and no run_command.
    """
```

Per-tool one-line descriptions live in a dict inside the generator
(name → short capability line). Capability framing only: describe what
the tool does, never reference other tools by name.

### 2. Wire the nudge into prompt assembly

Four assembly points. Each appends the nudge generated from its
registry's actual tool specs:

#### a. v1 loop: `ralph/context.py::build_system_prompt`

Uses `tools/loop_registry.py` (CORE + CODE tools). Append the nudge to
the base prompt.

#### b. v2 loop: `ralphman/loop/context.py::build_system_prompt`

Uses `tools/loop_registry_v2.py` (CORE + CODE + progress_update).
Append the nudge.

#### c. Review/consolidation agent: `ralphman/agent/runner.py::_build_system_prompt`

The runner knows its registry (the `registry` parameter; default
review_registry, consolidation passes consolidation_registry). Generate
the nudge from that registry's specs and append after the instructions
text.

#### d. Chat: `ralphman/chat_engine/context.py::build_chat_messages`

Uses `tools/chat_registry.py` (full set). Append the nudge after the
compact-tool note (same append pattern as `COMPACT_TOOL_NOTE`), so it
rides on every system message even when `chatSystemPrompt` is
user-configured.

### 3. Remove the hardcoded tool-guidance paragraphs

The nudge is now the single source of tool guidance. Remove the
duplicated paragraphs:

- `shared/prompts.py::DEFAULT_PROMPT`: remove the "Prefer the file tools
  over shell equivalents..." paragraph and the code-tools paragraph.
  Keep the "You have N tools" list (fix the count to match the registry)
  and the work-loop/rules sections.
- `ralphman/settings/defaults.py::REVIEW_TOOL_GUIDANCE`: remove the
  entire constant (or reduce it to nothing) — the review steps'
  systemPrompts keep their role text only; the nudge carries tool
  guidance. Update the two default `reviewPipeline` steps that append
  it.
- `ralphman/data/settings.json` (live override layer): update the
  `reviewPipeline` step prompts and `chatSystemPrompt` to drop the
  hardcoded tool-guidance paragraphs, keeping role text.
- `ralphman/settings/defaults.py::chatSystemPrompt` default: remove the
  tool-guidance paragraphs, keep the role text.
- Keep the "read whole regions, not fragments" guidance: move it into
  the nudge's file-tools section (one line) or keep it in the base
  prompt guidance — decide by cohesion, but it must survive somewhere.

### 4. Tests

- Test `tool_precedence_nudge()` with: the full tool list, the read-only
  list, a list with no code tools, and an empty list.
- Test section omission (no write tools → section 2 lists only
  read_file/search_file; no code tools → section 1 omitted).
- Test that each of the four assembly points appends the nudge.
- Test that the consolidation agent's prompt contains the read-only
  variant (it reuses the review registry).
- Update existing tests that assert on the removed paragraphs
  (e.g. `ralphman/tests/test_settings_defaults.py` checks that review
  step prompts end with `REVIEW_TOOL_GUIDANCE`).

## Constraints

- The nudge must be appended, never replace, the base prompt text.
- The generator must not import from registries at module level (circular
  imports). Pass tool names as arguments; callers read their registry.
- Tool names come from the registry specs at runtime — never hardcoded
  in the generator.
- Follow AGENTS.md: no goal/file numbers in comments, full test suite
  before completing.
- The nudge must not reference tools that aren't in the registry.

## Verification

- `python run_tests.py` (full suite) passes.
- Build a v2 loop system prompt: contains the full precedence block.
- Build a review agent system prompt: read-only variant, no
  code_edit_node/code_wrap_node/write_file/edit_file mentioned.
- Build a chat system prompt: contains the block after the compact note.
- Grep for the removed paragraphs: no remaining copies in defaults or
  settings.json.