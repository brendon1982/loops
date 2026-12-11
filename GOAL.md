# Goal 26: Improve board_search indexing (comments, pipeline data)

`board_search` (FTS5 over `card_search`) currently indexes only:

- card title + description (source `card`)
- goal title/body/prompt from the goal DB (source `goal`)
- feature title + description (source `feature`)

So comments, pipeline events, and proposals are invisible to search —
a user (or agent) looking for "the review that failed" or a phrase that
only appears in a comment finds nothing.

## Scope

1. Index card **comments** into `card_search` (new source, e.g.
   `comment`): `ralphman/board.py::_index_card` (or a sibling) should
   add the comment texts; `add_comment` / `remove`-style paths and
   `refresh_card_search` must keep the index in sync.
2. Index **pipeline data** for features: at minimum the pipeline step
   errors and proposal titles/bodies (source e.g. `pipeline`), so a
   failed review round is findable by its error text or proposal
   title. Full pipeline event transcripts are probably too noisy to
   index — decide and document the cut.
3. Keep the existing sources and behaviour intact; the search result
   shape (`board_search` output) should gain the new sources without
   breaking current callers.
4. Tests: seeding a comment / pipeline row makes it findable via
   `board_search`; deleting/updating the source row removes or
   refreshes the index row; existing search tests still pass.

## Out of scope

- The `feature_pipeline` chat tool itself (Goal 25) — search finds the
  data; the tool renders it.
- Indexing goal-DB `iterations` / `progress` / `exported` tables
  (separate, lower priority).
