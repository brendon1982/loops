# Goal: Prompt-file injection helper (shared/prompt_files.py)

Add a shared helper that reads "prompt files" from the workspace and
returns them as injectable sections. This is the backend piece of the
prompt-file injection feature; wiring it into the v2 loop and chat
happens in goal 12.

## What to build

1. **`shared/prompt_files.py`** with one public function:

   ```python
   def guidance_sections(workspace, prompt_files, per_file_cap=8000):
       """Return [(header, content), ...] for existing, readable files.

       - header is the file name (e.g. "AGENTS.md")
       - skips missing/unreadable files silently
       - rejects absolute paths and any path containing ".."
       - caps each file at per_file_cap chars, appending
         "\n\n... [truncated]" when cut
       - preserves the order given in prompt_files
       """
   ```

   Reuse the truncation pattern from `read_text()` in
   `ralphman/loop/context.py`.

2. **Settings** in `ralphman/settings.py`, following the existing
   `progressPromptLimit` pattern (default dict entry + validation):
   - `promptFiles`: list of workspace-relative paths, default
     `["AGENTS.md"]`. Validate: list of strings, no absolute paths, no
     `..` components.
   - `promptFileLimit`: integer, default `8000`, minimum `1000`.
   - `projectGuidanceHint`: string, default
     `"The following files contain project conventions. Follow them
     when writing or editing code."` — this preamble line is injected
     above the file sections.
   Add all three to the settings validation/normalization paths that
   `progressPromptLimit` already participates in.

3. **Tests** — new `shared/tests/test_prompt_files.py` (check where
   existing shared tests live first): missing files skipped, traversal
   and absolute paths rejected, truncation marker applied, order
   preserved, and settings defaults/validation for the three new keys.

## Steps

1. Read `ralphman/settings.py` and `ralphman/loop/context.py` first.
2. Build the helper + settings + tests.
3. Run the new tests plus any settings tests; all must pass.
4. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- No wiring into prompts yet — that is goal 12. This goal only adds the
  helper, the settings, and tests.
- Keep new files under 500 lines.