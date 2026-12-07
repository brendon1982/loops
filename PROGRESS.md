# Progress

## State

Bug fixed and verified: "Goal file not found:" when creating a new goal.

Root cause (frontend, `ralphman/static/app.js`):
* `openEditor("New Goal", "", "")` set `state.selected = ""` (empty string),
  but `saveGoal()` only treated `state.selected === null` as "new goal" mode.
* So saving a new goal like `0001.md` took the rename branch and sent
  `PUT /api/goals/` with `{"name": "0001.md"}`; the server then tried to
  rename the non-existent source `goals/` and returned
  `Goal file not found:`.

Fix:
* `openEditor()` now stores `name || null`, so the New Goal mode keeps
  `state.selected === null` and `saveGoal()` correctly calls
  `POST /api/goals` (create) for new files.
* Added a client-side guard: saving a new goal with an empty name shows
  "Please enter a file name." instead of making a doomed request.

Verification:
* API test (temp copy of ralphman on port 8765): create `0001.md`, read,
  edit content, rename to `0002.md`, list, delete — all correct.
* Frontend test (Node with DOM stub loading the real app.js):
  - New Goal + name `0001.md` + Save -> `POST /api/goals` (no PUT). PASS
  - Edit content -> `PUT /api/goals/0001.md {"content": ...}`. PASS
  - Rename -> `PUT /api/goals/0001.md {"name": "0002.md"}`. PASS
  - Empty name -> friendly error, no request. PASS
* `node --check` passes on app.js. Test server and temp folder removed.

## Next

None — goal achieved.
