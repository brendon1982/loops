# Progress

## CS5: expose compactAtPercent in the settings window — COMPLETE

- `ralphman/static/partials/view-settings.html`: added "Compact at percent"
  number input (min 1, max 100) with hint, directly after the Context window
  field in the Model & API section.
- `ralphman/static/js/settings.js`: wired all five touch points following the
  boardQueryLimit pattern — el map, field table, populate, collect, and
  client validation mirroring the server rule ("Compact at percent must be
  between 1 and 100.").
- `ralphman/tests/settings.test.js`: added `compactAtPercent: 80` to the
  fixture, the element to the setup map, save-payload assertions (75), and a
  new validation-failure test for value 101.
- Verification: `node ralphman/tests/settings.test.js` → 67 passed, 0 failed;
  `python -m unittest ralphman.tests.test_settings` → 84 tests OK (unchanged).
- No backend changes; engine reads the setting fresh each turn, so a saved
  change takes effect on the next model call in an in-flight chat.