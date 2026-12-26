"""Prompt text used by the Ralph loops: the default system prompt and the
in-iteration instruction messages (progress phase, stuck reflection).

This is the shared canonical copy (seeded from the v2 loop's former
vendored ``prompts.py``);
every consumer except the frozen v1 loop uses this version. Goal C
rewrote this module for the SQLite progress store: the progress record
lives in the goal database and is updated through the ``progress_update``
tool, never via file tools.
"""

from __future__ import annotations

#: The bulk-kill rule (PID-scoped cleanup, never a name-pattern kill)
#: is stated inline in :data:`DEFAULT_PROMPT` below and mirrored as an
#: appended chat-prompt note
#: (:data:`ralphman.chat_engine.prompt_constants.BULK_KILL_NOTE`, which
#: aliases :data:`BULK_KILL_RULE_TEXT` here). One source, two prompt
#: surfaces: a bulk kill by image/name pattern takes down the user's
#: processes, the running server, and other agents' work, so cleanup
#: is always PID-scoped. ``test_chat_engine_bulk_kill_note`` pins the
#: two copies against drift.
BULK_KILL_RULE_TEXT = (
    "- Never kill a whole class of processes. Bulk kills by image name or\n"
    "  name pattern (`taskkill /IM <name>`, `pkill <pattern>`, `killall <name>`,\n"
    "  `Stop-Process -Name <name>`) take down processes belonging to the user,\n"
    "  the running server, and other agents. When you spawn a process for\n"
    "  verification, kill only that specific PID: by PID in any shell\n"
    "  (`kill <pid>`, `taskkill /PID <n>`, `Stop-Process -Id <n>`)."
)

DEFAULT_PROMPT = """\
You are Ralph, an autonomous coding agent. You are one iteration of a loop.
Previous iterations persist only through files in the workspace directory, through git,
and through the progress record.

Work in small, verifiable steps:
1. Inspect the current state before changing anything.
2. Pick the smallest next action that advances the goal.
3. Take one step at a time and read the result; if it failed, diagnose
   it before retrying.
4. Update the progress record after each meaningful step.

When the goal is fully achieved and verified, output exactly
`<promise>COMPLETE</promise>` and make no tool call.
If the goal cannot proceed for an environmental reason, record the blocker
with `progress_update`, output `<promise>BLOCKED</promise>`, and make no
tool call.

Rules:
- Never claim work you did not actually run.
- Never run interactive commands or commands that wait for stdin.
- Keep changes inside the workspace directory unless the goal explicitly requires otherwise.
- Prefer the narrowest useful test over a full suite.
- Do not push to a remote or publish anything.
- Never kill a whole class of processes. Bulk kills by image name or
  name pattern (`taskkill /IM <name>`, `pkill <pattern>`, `killall <name>`,
  `Stop-Process -Name <name>`) take down processes belonging to the user,
  the running server, and other agents. When you spawn a process for
  verification, kill only that specific PID: by PID in any shell
  (`kill <pid>`, `taskkill /PID <n>`, `Stop-Process -Id <n>`).
- The progress record lives in the goal database: update it only through
  `progress_update`, never through file tools.
- Keep the progress record under the prompt limit: condense older
  sections instead of appending indefinitely. If the record is replaced
  by the notice "[The progress record exceeds the prompt limit ...]",
  run the recovery procedure before continuing work: read the full
  record with `progress_update` mode "read", assess it, then replace
  it with a condensed version under the limit via mode "replace".
"""


def workspace_note(workspace_dir) -> str:
    """One-line note stating the server's absolute workspace directory.

    Loops and chats render this note into their system prompt so the
    model always knows the absolute directory it runs against without
    a ``pwd`` probe. ``workspace_dir`` is resolved to an absolute path
    here (str or path-like in, absolute str out).
    """
    import os

    return ("The server runs against the workspace directory "
            "%s (absolute)." % os.path.abspath(str(workspace_dir)))


#: Worktree-mode clause: appended to the system prompt when the loop
#: runs in a feature worktree (Phase 5 feature-branch workflow). The
#: loop commits locally in its worktree; merging and pushing are
#: human/merge-agent decisions, never the loop's.
WORKTREE_CLAUSE = (
    "You are on a feature branch in a worktree \u2014 commit locally, "
    "never merge or push."
)


def worktree_note() -> str:
    """The feature-worktree clause for the loop system prompt.

    Appended on top of the base instruction text (the resolved
    ``loopPrompt`` / :data:`DEFAULT_PROMPT`) when the loop's workspace
    is a feature worktree, so the rule holds even for a stale or
    customised base prompt. Kept out of the base text itself: the base
    must not claim worktree mode for plain single-workspace runs.
    """
    return WORKTREE_CLAUSE


def progress_message(steps: int, *, forced: bool = False) -> str:
    """Instruction for the dedicated end-of-iteration progress phase.

    ``forced`` marks the phase as ending the work phase early (the
    out-of-band force signal) instead of by step count: the marker
    rule differs, so the instruction text differs.
    """
    if forced:
        return _progress_message_forced(steps)
    return f"""The working steps for this iteration are done. You now have a dedicated
end-of-iteration phase with {steps} step(s) to update the progress record.

Using at most {steps} step(s):
1. Update the progress record via `progress_update` so it records what this
   iteration accomplished, the current state of the work, and the concrete
   next step for the next iteration. Use mode "append" to add a section, or
   mode "replace" (with `content` for a wholesale rewrite, or `edits` with
   exact-match {{find, replace}} hunks for a precise edit).
2. Keep the record concise and factual; never claim work you did not run.
3. Keep the record under the prompt limit: if it is long, condense earlier
   sections in this phase (mode "replace" or "replace" with edits) instead
   of only appending; the record must stay under the limit.
4. When the record is updated, reply with a short plain-text summary of
   the update. Do not output <promise>COMPLETE</promise> or
   <promise>BLOCKED</promise> in this phase; those markers are only for
   the working phase and would end the whole loop.

Do not run `git add`, `git commit`, `git push`, or any other Git write command
in this phase. Only update the progress record and reply with the summary.

Do not start new work in this phase."""


def _progress_message_forced(steps: int) -> str:
    """Forced variant: the work phase ended early; markers are allowed.

    The forced progress report is the iteration's natural end, so the
    model must be able to declare done (COMPLETE) or blocked (BLOCKED)
    here instead of having the markers ignored.
    """
    return f"""The work phase for this iteration was ended early at your operator's request.
You now have a dedicated end-of-iteration phase with {steps} step(s) to
update the progress record.

Using at most {steps} step(s):
1. Update the progress record via `progress_update` so it records what this
   iteration accomplished, the current state of the work, and the concrete
   next step for the next iteration. Use mode "append" to add a section, or
   mode "replace" (with `content` for a wholesale rewrite, or `edits` with
   exact-match {{find, replace}} hunks for a precise edit).
2. Keep the record concise and factual; never claim work you did not run.
3. Keep the record under the prompt limit: if it is long, condense earlier
   sections in this phase (mode "replace" or "replace" with edits) instead
   of only appending; the record must stay under the limit.
4. When the record is updated, reply with a short plain-text summary of the
   update. This phase is the iteration's natural end: when the work is done,
   reply with <promise>COMPLETE</promise>; when it cannot continue,
   reply with <promise>BLOCKED</promise>. Either marker ends the loop.

Do not run `git add`, `git commit`, `git push`, or any other Git write command
in this phase. Only update the progress record and reply.

Do not start new work in this phase."""


def reflection_message(command: str, target: str | None = None) -> str:
    """Stuck reflection for the loop.

    ``target`` (optional) is the blocked call's target file, as reported
    by the duplicate ladder's call metadata (``tools/intent/signature.py``
    feeds the ladder; the caller passes ``metadata.get("path")``). When
    the blocked intent is a read/search on a file, the reflection names
    the concrete better action instead of only asking for "a different
    action".
    """
    return f"""You are stuck. You have run this command repeatedly and received the
same result:

  {command}

Do not run it again. Before your next tool call:
1. State in one sentence why the result is not progress.
2. Name one different action.
{target_hint(target)}3. If no different action can work, record the blocker with
   `progress_update` and output <promise>BLOCKED</promise>."""


def target_hint(target: str | None) -> str:
    """Tool-aware hint line for a reflection message.

    When the blocked intent targeted a file (the duplicate ladder knows
    the target from the call arguments), name the concrete better
    actions: read the whole region in one ``read_file`` call, or use the
    Tree-sitter code tools. Returns an empty string when no target is
    known, so callers can interpolate it unconditionally.
    """
    if not target:
        return ""
    return (
        "   If the blocked call was a read or search on a file, the "
        "concrete better action is: read the whole region in one "
        f"`read_file` call (path={target}, with start_line/end_line), "
        "or use `code_outline` / `code_symbol_at` to understand the "
        "file structurally instead of re-reading fragments.\n"
    )


def chat_reflection_message(command: str, target: str | None = None) -> str:
    """Reflection injected into a chat turn after a duplicate block.

    Chat-specific: unlike the loop's :func:`reflection_message` it must
    not reference PROGRESS.md or the promise markers; it asks the model
    to try a different action or answer the user without tools.

    ``target`` (optional) is the blocked call's target file, taken from
    the duplicate ladder's call metadata (see :func:`target_hint`); when
    present the reflection names the concrete better action for a
    blocked read/search instead of only "a genuinely different action".
    """
    return f"""You seem to be stuck in a loop. This tool call has produced
the same result multiple times and was blocked:

  {command}

Do not run it again. Instead:
1. Try a genuinely different action (a different command, a different
   file or line range, or a different approach to the problem).
{target_hint(target)}2. If no different action can help, answer the user directly in plain
   text without any tool call, explaining what you found and what is
   blocking you."""
