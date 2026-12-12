# Goal 63: Extract the settings validation-test helper in settings.test.js

`dup_lint.py` flagged 16 near-identical test blocks in
`ralphman/tests/settings.test.js` (the "rejects ..." validation tests,
lines ~655-880). Each block follows the same shape:

```js
it("rejects <field> below <n>", async () => {
  setup();
  await mod.refresh();
  el.<settingEl>.value = "<bad value>";
  const ok = await mod.save();
  expect(ok).toBe(false);
  expect(el.settingsMessage.textContent).toContain("<expected message>");
  // some also assert no POST was made:
  const saveCall = fetchMock.calls.find((c) => c.method === "POST");
  expect(saveCall).toBeFalsy();
});
```

The only things that vary between blocks are: the setting element, the
bad value, the expected error-message substring, and whether the
no-POST assertion is present. This is genuine duplication worth
extracting — unlike the api.js endpoint wrappers, which are intentional
API surface.

## What to do

### 1. Add a helper near the top of the test file (after `setup`/`flush`)

```js
async function expectRejected(settingEl, badValue, expectedMessage,
                              { noPost = false } = {}) {
  setup();
  await mod.refresh();
  el[settingEl].value = badValue;
  const ok = await mod.save();
  expect(ok).toBe(false);
  expect(el.settingsMessage.textContent).toContain(expectedMessage);
  if (noPost) {
    const saveCall = fetchMock.calls.find((c) => c.method === "POST");
    expect(saveCall).toBeFalsy();
  }
}
```

Adjust the signature to whatever the file's existing conventions
suggest (naming, whether `setup()` takes args, etc.). Keep the helper
small and obvious — it is test scaffolding, not production code.

### 2. Convert the 16 flagged blocks to use the helper

Each becomes a one-liner-ish call, e.g.:

```js
it("rejects a max tokens below 1", async () => {
  await expectRejected("settingMaxTokens", "0", "Max tokens");
});
```

Convert only the blocks that match the shape exactly. Leave alone any
"rejects" test that does extra work (e.g. the pipeline-step tests that
click buttons and dispatch input events, or tests that assert payload
contents) — those are not duplicates of this shape.

### 3. Verify

- Run the JS suite: `node ralphman/tests/run-all.js` (or the settings
  test file alone if the harness supports it). All settings tests must
  pass, with the same count as before — no tests removed or skipped.
- Run `python dup_lint.py` and confirm the 16-member group is gone
  (or shrunk to the genuinely-different leftovers).
- Run the full Python suite (`python run_tests.py --python-only`) to
  confirm nothing else regressed.

## Constraints

- Pure refactor of test code: no behavior changes, no assertion
  weakening. The same validations must still be exercised.
- Do not touch production code (`ralphman/static/js/settings.js` or
  friends) — this goal is test-only.
- Keep the helper's name and shape consistent with the file's existing
  test helpers.
