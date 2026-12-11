# Goal 42: Goal dialog — "Goal" tab surfacing body, progress, prompt, tags, links, comments

The goal dialog currently has two tabs (Events, History). The full goal
breakdown (`goal.body`) is fetched on open but only rendered in the
backlog edit form — for every other column it is silently discarded.
The progress record, prompt, tags, links, and comments have no UI at
all. This goal adds a third tab, **"Goal"**, as the new default tab:
the "what is this and what happened" view.

Depends on Goals 40 and 41 (the read/write endpoints).

## Design

Tab order becomes **Goal · Events · History**, with Goal active by
default on open. The existing Events and History tabs keep their
current behaviour (Events gets restructured in Goal 43; History is
touched in Goal 44).

The Goal tab renders, top to bottom:

1. **Body** — the full goal breakdown text, read-only, for *every*
   column. Rendered from the `goal` object already returned by
   `GET /api/board/cards/<id>`. The backlog edit form is unchanged and
   still edits title/description/goal-text as today.
2. **Progress record** — a "Latest progress" block showing the
   `progress.text` and its `updated` timestamp (from the extended card
   response, Goal 40). Empty state: "No progress recorded yet."
3. **Prompt** — a collapsed-by-default disclosure ("Show system
   prompt") containing `goal.prompt`. Long text; rarely needed; must
   be inspectable.
4. **Tags** — chips rendered from the tags endpoint. For backlog cards
   the chips are editable inline (add via a small input, remove via a
   per-chip button) calling the Goal 41 endpoints; for other columns
   read-only.
5. **Links** — rows for each link from the links endpoint, labelled by
   kind ("depends on", "blocks", "linked to") with the target goal's
   title; clicking a row opens that goal's dialog via the existing
   `openGoal`. Read-only (no create/remove UI).
6. **Comments** — a thread at the bottom: author, timestamp, text per
   comment, oldest first, plus an add-comment box (textarea + submit)
   calling the Goal 41 endpoint. Allowed in every column (comments are
   annotations, not edits). After a successful add, refresh the thread.

## Scope

1. `ralphman/static/partials/view-board.html`: add the Goal tab button
   and `#goal-detail` section to the goal dialog markup.
2. `ralphman/static/js/board.js`: new module section for the Goal tab
   — fetch and render the six blocks above; wire tag editing and
   comment submission to the new endpoints; extend `api.js` with the
   new endpoint calls.
3. Tab switching follows the existing `setGoalTab` pattern (hidden
   attributes + active class); lazy-fetch the tab's data on first
   activation where practical (the card fetch already happens on open,
   so body/progress/prompt come free; tags/links/comments can load on
   first tab activation).
4. Styling in `ralphman/static/css/board.css` consistent with the
   existing dialog styles (chips, comment rows, disclosure).
5. Update the dialog's header comment block in board.js to describe
   the new tab structure.

## Explicitly out of scope

- Changes to the Events tab (Goal 43) or History tab (Goal 44).
- Link creation UI.
- Rendering the progress record's history (only the latest record;
  the store keeps a single row anyway).

## Acceptance criteria

- Opening any goal shows the Goal tab by default with the full body
  rendered (not just in backlog edit mode).
- Progress, prompt (collapsed), tags, links, and comments all render
  from the API; tags are editable for backlog cards; comments can be
  added in any column and appear immediately.
- Clicking a link row opens the linked goal's dialog.
- Existing Events/History tab behaviour is unchanged.