# Progress

## State

Goal achieved. Creating a new goal in RalphMan pre-populates the goal
text area with the template:

```
# Goal

The goal

## Acceptance criteria
- 
```

Changes this iteration:
* `ralphman/static/js/goals.js`: added `NEW_GOAL_TEMPLATE` constant
  (`"# Goal\n\nThe goal\n\n## Acceptance criteria\n- "`) and the
  "New Goal" button now opens the editor with that template in the
  content area instead of an empty string.
* `ralphman/tests/goals.test.js`: 3 new behavior-based tests:
  * clicking "New Goal" pre-populates the text area with the template;
  * saving a new goal with only a name sends the template as content;
  * editing an existing goal shows and saves its original text
    unchanged (no template injection).

Verification (run this iteration):
* `node ralphman/tests/run-all.js` -> 29/29 tests pass, 4/4 files pass
  (goals 11, feeder 6, nav 4, runs 8).

## Next

None - goal achieved.
