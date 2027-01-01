# Subagent Delegation: The Adoption Surface

How the system answers the question "where does this work go", and
how the model is taught to answer it. The authoritative playbook is the
`subagent-delegation` skill (`src/ralphman/skills/subagent-delegation/
SKILL.md`); this doc is the cross-cutting view — the routing model, the
three adoption layers, and the mechanics the layers teach.

## The three-tier routing model

A chat turn has three homes for work:

| Tier | Shape of work | What it buys |
|---|---|---|
| **Inline** | a few tool calls | cheapest — no write-up, no park |
| **Subagent** | medium, self-contained; long process, bounded outcome | the process burns the subagent's context window, not the parent's |
| **Board** | durable, multi-iteration, lifecycle (tracked across sessions, sequenced, reviewed) | a tracked, resumable goal with a status |

The subagent fills the niche that sits badly on the board: work too
small for a goal's lifecycle but too context-heavy to burn the parent's
turn window (an investigation with a written report, a refactor, a code
review). The wrong choice costs both ways — inline work as a subagent
pays the park for nothing; board-shaped work as a subagent becomes an
untracked one-off. Durability is NOT the separator: subagent runs are
persisted and survive a restart just like board goals. What separates
them is the lifecycle: subagent runs have no status, no dependencies,
no card, and the subagent holds no board write tools.

## The three adoption layers

One idea is spread across three artifacts, each carrying what belongs
to it:

```
 chat turn (system prompt)
   └─ SUBAGENT_NOTE        purpose + the skill gate
        (prompt_constants.py; gated in context.py
         on has_subagent_tool)
              │  "before spawning, load the skill"
              ▼
   read_skill(subagent-delegation)
     = SKILL.md            the playbook: routing, brief
                           formula, report use, anti-patterns
              │  applied at the point of contact
              ▼
   subagent tool           per-call mechanics: what parks, what
   (tools/subagent/specs)  'brief' must carry, the '## Task'
                           convention, the batch digest
```

- **The note** says *why the mechanism exists* and *when the right kind
  of work is one*, plus the park semantics ("a park pauses the turn,
  it does not end it") — and gates everything else behind the skill.
- **The tool description** carries the per-call mechanics at the point
  of contact: the brief is the complete task description, the subagent
  cannot ask questions, the `## Task` heading convention, one call per
  independent task, and the mandatory per-spawn `workspace` scope.
- **The skill** carries the full playbook: the routing decision, the
  six-part brief formula, how to use `open_questions` and
  `test_results` as the two-way channel, the anti-patterns, a worked
  example.

The note deliberately does NOT restate the playbook. A model that only
ever sees the note would learn the purpose but not the craft; a note
that duplicated the skill would double every future edit to the brief
formula and drift from it silently. The gate ("load the skill before
spawning") makes the skill's cost — one `read_skill` call — paid only
when delegation is actually about to happen.

## The mechanics, as they are

- **Park**: the `subagent` call parks the turn like a watch call does —
  the call dangles in the persisted history, the conversation pauses
  (`subagent_parked` event).
- **Run**: each call becomes a durable run record; the worker executes
  the brief off its dedicated queue (`src/ralphman/subagent/worker.py`).
  Batches are grouped per message for delivery purposes; the worker's
  execution scheduling is an internal detail no adoption layer teaches.
- **Workspace scope**: every spawn carries a mandatory `workspace`
  argument — the absolute path of an existing directory the run's
  file tools and shell commands operate against. It is validated at
  spawn time (required, absolute, exists, a directory), persisted on
  the run record, and executed against verbatim: the worker never
  falls back to the spawning chat's scope or a server default. The
  scope is per spawn, not inherited — a parent can delegate work in
  a different directory than its own chat (a git worktree, a sibling
  checkout) and the subagent operates there directly.
- **Digest**: when the parked batch settles, the delivery layer
  (`src/ralphman/subagent/parking.py`) appends ONE tool result per dangling
  call — a bounded digest: status, run id, iteration count, error, the
  report fields, and a character-capped transcript tail
  (`src/ralphman/subagent/digest.py`) — then fires ONE resume for the
  batch, never one per run. Settlement is batch-scoped: one assistant
  message's `tool_calls` array is the batch, the chat's message table
  is the source of truth (`src/ralphman/chat_engine/batch_settle.py`), and
  the resume starts only when every announced call — including watch
  siblings from the same message — has a tool result.
- **Durability**: runs persist and are recovered after a restart by
  resuming from their transcript (`src/ralphman/subagent/recovery.py`).
- **Bounded give-up**: a job the worker keeps failing is retried up to
  the consumer loop's bound and then dead-lettered — and on that pass
  the worker drives the run to terminal `failed` (the error names the
  give-up) and fires the delivery hook, so the parked parent chat still
  gets an explicit failure tool result. The parent is never left
  waiting on a job that will never execute; manual cancel remains the
  control for deliberately long runs (there is no wall-clock timeout).
- **The report channel**: the subagent's REQUIRED final act is filing
  `subagent_report` (summary, status, files_touched, test_results,
  open_questions); a run that ends without filing is treated as failed.
  The digest carries those fields back to the parent, which is the
  parent's entire verification surface — the full transcript is
  readable per run id (`subagent_transcript`, chat-only).

## The skill consumer story

Skills are shared across three consumers — the chat turn, the board
loop, and a subagent run — with a per-consumer enable map
(`settings["skills"][<consumer>]`, `src/ralphman/shared/skills.py`). A subagent run
gets a level-1 skills listing built with the `subagent` consumer, can
call `read_skill`, and workspace skills work as anywhere else. Every
built-in skill ships **disabled by default** for the subagent: the
built-ins are parent-side playbooks (board orchestration, delegation
itself), and a brief hands a subagent a playbook only through an
explicit opt-in (`true` in the subagent enable map).