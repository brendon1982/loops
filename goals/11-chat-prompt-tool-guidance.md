# Reword the chat system prompt: bring it in line with the loop prompt's tool guidance

The chat system prompt (`chatSystemPrompt` setting / `CHAT_SYSTEM_PROMPT`
default) is much thinner than the loop prompt (`shared/prompts.py`
`DEFAULT_PROMPT`). It tells the model to prefer `search_file` over
grep/sed chains and to stop after 2-3 searches for the same concept, but
says nothing about the Tree-sitter code tools the chat assistant also
has (`code_outline`, `code_symbol_at`, `code_find_def`, `code_find_node`,
`code_edit_node`, `code_wrap_node`). Observed consequence: the assistant
defaults to `run_command` + `sed` line-range slicing to read code,
re-reading the same region fragment by fragment, instead of reading the
whole region once or using the structural tools.

Depends on the single-source goal (the reword edits one canonical copy,
not two).

## 1. Port the loop prompt's tool guidance

Add to the chat prompt, adapted to the chat's tool set (the chat has the
board/goal/feature tools and `chat_rename`, which the loop does not; the
loop has `progress_update`, which the chat does not):

- Prefer the Tree-sitter code tools over text search for Python,
  JavaScript, and Go files: `code_outline` to understand a file's
  structure, `code_find_def` to locate a symbol, `code_find_node` to
  find code by shape, `code_symbol_at` to check what a line belongs to.
- Prefer `code_edit_node` over `edit_file` for whole-function/class
  edits; the order is `code_outline` (locate) -> `code_edit_node` (edit)
  -> `code_symbol_at` (verify).
- Keep the existing `search_file`-over-grep guidance and the 2-3-search
  rule.

## 2. Add the fragmented-read rule (the observed pathology)

Add an explicit rule for the slicing behavior: when the assistant has
read fragments of the same file or region more than once, read the whole
region in one `read_file(path, start_line, end_line)` call instead of
slicing it with repeated partial reads. This is the rule whose absence
produced the repeated `sed -n` slices in the incident that motivated
this work.

## 3. Keep the chat-specific parts

The existing chat-specific guidance stays: the tool inventory sentence
(commands, files, board, loop runs), the `chat_rename` note, and the
"current chat's title is provided in the system context" line. The
reword adds to the prompt, it does not replace the chat-specific
content with the loop's.

## 4. Update the settings file copy

The live `ralphman/data/settings.json` carries its own copy of the
prompt (it was seeded from the old default). After the reword, update
the settings file's `chatSystemPrompt` to the new text as well — or
remove the key so the default applies — so the running server picks up
the new guidance. Document which was chosen.

## 5. Make the chat reflection message tool-aware (companion change)

`shared/prompts.py` `chat_reflection_message` (and the loop's
`reflection_message`) say "try a genuinely different action" without
naming alternatives. When the blocked intent is a read/search on a
file, the reflection should name the concrete better action: read the
whole region in one `read_file` call, or use `code_outline` /
`code_symbol_at`. The duplicate ladder already knows the target file
and line range from the call arguments (`tools/intent/signature.py`);
pass them into the message.

## Tests

- `test_settings_defaults.py` (or the context test) asserts the new
  prompt text contains the Tree-sitter tool names and the
  fragmented-read rule.
- The empty-string fallback test still passes (the new text is the
  default).
- A reflection-message test: a blocked read intent on a file produces a
  message naming `read_file` / `code_outline` and the target file.
- Run the full suite before completing.

## Dependencies

Depends on the chat-prompt single-source goal (edit one canonical copy).