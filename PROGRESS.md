# Progress — Goal 15: Features board UI

## Status: COMPLETE — all suites pass

## Done this iteration

Applied the three diagnosed fixes plus two follow-on fixes:

1. **harness.js**: added a `not` wrapper to `expect` (inverts toBe/toEqual/
   toBeTruthy/toBeFalsy/toBeUndefined/toBeNull/toContain/toHaveLength;
   toThrow/toRejectWith excluded). Fixes "the board has no manual creation
   controls".
2. **board.test.js**: the two system start/stop tests now use a stateful
   status route (`body: () => status`, flipped after the click) instead of
   two sequential `GET /api/scheduler/status` routes (installFetch is
   first-match). Fixes both system-endpoint tests.
3. **board.test.js**: added `GET /api/board/features/f2` (+ history) routes
   to the default setup so `openFeature("f2")` resolves. Fixes "the feature
   dialog lists the goals with open and move actions".
4. **main.js**: renamed the el-map key `btnFeatureSave` → `btnSaveFeature`
   to match board.js's `el.btnSaveFeature` usage (this was the boot
   failure in main.test.js and the el-wiring cross-check failure).
5. **css.test.js**: btn-cluster count 5 → 6 (the board view now has three
   clusters: header system controls, feature dialog footer, goal dialog
   footer).

## Verification

- `node ralphman/tests/board.test.js`: **47 passed, 0 failed**
- `node ralphman/tests/run-all.js`: **11/11 test files passed**
- `python -m unittest discover ralphman/tests`: **541 tests, OK**
- Spot checks: `/api/system/start` + `/api/system/stop` exist in
  server.py and api.js; no "New Card"/"New Feature"/`btn-new-card`
  anywhere in `ralphman/static/`.

## Acceptance criteria

- [x] Board is full-width and features-first; goals nested (view-board.html,
      board.js, board.css).
- [x] Feature and goal dialogs support reading and editing at both levels.
- [x] Manual creation gone from the UI; chat-bot creation endpoints
      unchanged (Python suite green).
- [x] JS tests pass; full test suite passes.
