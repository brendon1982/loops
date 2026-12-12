# Goal — Log the swallowed `publish_reviewable` failure and correct its docstring

## Context

`publish_reviewable` in `ralphman/coordinator/publishing.py` is the
scheduler-to-coordinator handoff: it publishes the durable
`feature.reviewable` event that the pipeline consumer reads to start
a review pipeline. It is deliberately best-effort — a pipeline run
must never die because the event bus hiccuped, and the hook must
never raise into the scheduler thread.

Two problems with the current implementation:

1. **The swallow is silent.** The `except Exception: pass` discards
   the failure with no log record, violating the repo's
   failure-logging discipline (AGENTS.md): every `except` that
   discards an exception must emit a log record so the failure is
   diagnosable after the fact. A failed handoff strands the feature
   in `reviewing` with no pipeline ever running, and today there is
   no trace of why.
2. **The docstring promises a recovery path that does not exist.**
   It claims: *"when it fails the feature stays `reviewing` and the
   user can re-trigger the round (the housekeeping sweep and crash
   recovery both see a stale `reviewing` feature)."* Neither is
   true: the housekeeping sweep only refreshes the attention flag,
   and crash recovery only fails the stale run and flags the
   feature. There is currently no re-trigger action at all. (A
   companion goal adds the `feature_rerun_pipeline` chat tool that
   becomes the real re-trigger; this goal must not depend on it.)

## What to do

### 1. Add the log record

In `publish_reviewable`, keep the swallow and the control flow
exactly as they are — only add the log record:

    except Exception:  # noqa: BLE001 - the hook must not raise
        logger.warning(
            "coordinator: feature.reviewable publish failed for "
            "feature %s (card %s); the feature stays reviewing with "
            "no pipeline queued",
            feature_id, card.get("id"), exc_info=True)

Use the module's existing `logger` (add `import logging` and
`logger = logging.getLogger("ralphman.coordinator")` if the module
does not already have one — check the file first; sibling modules in
the package already use that logger name). Warning level with
`exc_info=True` is correct: this is an unexpected failure on a path
that should not fail, and the message must carry the feature id.

Do **not** convert the swallow into a re-raise, and do not change
what the function returns or when.

### 2. Correct the docstring

Rewrite the `publish_reviewable` docstring so it describes only what
the code does and what the operator can do:

- Keep: the best-effort rationale (the hook must never raise into
  the scheduler; a failed publish leaves the feature `reviewing`).
- Remove or correct the claim that the housekeeping sweep and crash
  recovery let the user re-trigger the round — neither re-triggers
  anything. State plainly that a failed publish leaves the feature
  stranded in `reviewing` with no pipeline queued, that the failure
  is logged at warning level, and that re-triggering is a deliberate
  operator action (the `feature_rerun_pipeline` chat tool, once it
  exists — phrase it so the docstring is true whether or not that
  tool has landed, e.g. "re-triggering is a deliberate operator
  action; never automatic").

### 3. Audit the sibling swallows in the same module (log only)

The other best-effort helpers in `ralphman/coordinator/publishing.py`
(`publish_pipeline`, `publish_event_row`) have the same bare
`except: pass` pattern. Apply the same discipline: keep the swallow,
add a `logger.debug(..., exc_info=True)` record naming the feature id
and the event type (these are deliberate best-effort fallbacks —
debug level per AGENTS.md, not warning). Do not change their control
flow. If a sibling's docstring repeats the false re-trigger claim,
correct it the same way as in step 2.

### 4. Tests

- A test that makes the durable publish raise (monkeypatch or a
  throwaway log whose `publish` raises) and asserts:
  - `publish_reviewable` does not raise;
  - a warning log record is emitted mentioning the feature id
    (use `self.assertLogs` on the `ralphman.coordinator` logger);
  - the same for the debug-level records from the sibling helpers.
- Follow the existing test patterns in `ralphman/tests/` (see
  `test_coordinator_recovery.py` and `tests/coordinator_helpers.py`
  for how the coordinator modules are exercised).

## Constraints

- Logging never changes control flow (AGENTS.md): every converted
  site keeps its existing swallow behavior.
- No changes to the coordinator's recovery, the housekeeping sweep,
  or any re-trigger logic — this goal is logging and documentation
  only.
- New or edited Python files must stay under 500 lines (AGENTS.md).
- Run the narrowest tests first, then the full suite
  (`run_tests.py` / `run_tests_parallel.py`) before completing.
- Commit only when the goal is fully achieved and verified.
