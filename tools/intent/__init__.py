"""Intent signatures for semantic duplicate detection.

The loop breaker keys on an *intent signature* instead of exact command
text: the primary file(s) touched plus the operation kind. Two calls with
different text but the same intent (e.g. "append one CSS rule" repeated
178 times, or re-reading slices of the same file) collapse to the same
signature, so the existing warn/block/stuck ladder fires early.

`intent_signature()` works for every tool type:

* `read_file`  -> ``read:<path>``
* `write_file` -> ``write:<path>`` (mode is ignored; appending to the same
  file repeatedly is the same intent)
* `edit_file`  -> ``edit:<path>``
* `search_file` -> ``search:<path>:<pattern>`` where `<path>` is the
  searched path (or ``*`` when omitted, meaning workspace-wide) and
  `<pattern>` is the search pattern verbatim. Different patterns are
  genuinely different searches and must not collapse; the same pattern
  on the same path is the duplicate the ladder should catch.
* `run_command` -> the command is parsed into ``<kind>:<target>`` where
  kind is one of read/write/append/test/commit/other and target is the
  primary file or directory touched (or a normalised command prefix).
  Chained commands (``&&``, ``||``, ``;`` outside quotes) are split into
  segments; each segment is classified and the signatures are sorted and
  joined with ``+`` into a composite key, so chain order does not matter.
  A leading ``cd <path>`` segment is stripped (the tool already pins the
  working directory, so it carries no semantic weight). Pipes are not
  split: a pipeline is one logical operation keyed on its first command.
* board tools -> per-goal operations collapse to ``goal:<goal_id>``;
  listing operations collapse to ``board:list:<column-or-filter>``.
  The tool names are `goal_list`, `goal_read`, `goal_create`,
  `goal_update`, `goal_delete`, `goal_move`, `board_history`,
  `goal_events`, `board_query`, `board_stats`, `board_search`,
  `goal_tag`, `goal_link`, `goal_comment`, `goal_watch`.
* feature tools -> per-feature operations collapse to
  ``feature:<feature_id>``; listing operations collapse to
  ``feature:list:<status-or-filter>``. The tool names are
  `feature_create`, `feature_list`, `feature_read`, `feature_update`,
  `feature_delete`, `feature_pipeline`, `pipeline_events`,
  `feature_watch`.

The implementation lives in focused sibling modules:

- ``tools/intent/shell.py`` — shell command parsing and classification
  (``shell_intent`` and its helpers).
- ``tools/intent/cards.py`` — board and feature tool signatures
  (``board_intent``, ``feature_intent``).
- ``tools/intent/signature.py`` — ``intent_signature``,
  ``canonical_json``, and ``operation_key``.

This package re-exports the public names so ``from tools.intent import
...`` keeps working unchanged.
"""

from __future__ import annotations

from tools.intent.cards import FEATURE_CARD_TOOLS
from tools.intent.cards import GOAL_CARD_TOOLS
from tools.intent.cards import board_intent
from tools.intent.cards import feature_intent
from tools.intent.shell import shell_intent
from tools.intent.signature import canonical_json
from tools.intent.signature import intent_signature
from tools.intent.signature import operation_key

__all__ = [
    "FEATURE_CARD_TOOLS",
    "GOAL_CARD_TOOLS",
    "board_intent",
    "canonical_json",
    "feature_intent",
    "intent_signature",
    "operation_key",
    "shell_intent",
]
