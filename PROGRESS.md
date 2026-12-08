# Progress

## Chat screen bug: empty state and open thread both visible — FIXED

### Diagnosis (confirmed)

`setPanelVisible()` in `ralphman/static/js/chat.js` toggles the `hidden` class
on `#chat-empty` and `#chat-thread` correctly. However, `.hidden { display:
none; }` in `static/css/base.css` has lower effective precedence than
`.chat-empty { display: flex; }` and `.chat-thread { display: flex; }` in
`static/css/components.css`, which is loaded later with equal specificity, so
the `hidden` class had no visual effect on those two elements.

### Changes

- `ralphman/static/css/components.css`: added
  `.chat-empty.hidden, .chat-thread.hidden { display: none; }` before the
  `.chat-empty` / `.chat-thread` rules. These selectors have higher
  specificity (two classes vs one), so the hide rule wins regardless of
  stylesheet load order.
- `ralphman/tests/chat.test.js`: added regression test "hides the chat panels
  via CSS regardless of stylesheet order". It parses `base.css` and
  `components.css`, and asserts:
  - `.hidden` in base.css still resolves to `display: none`;
  - `.chat-empty` / `.chat-thread` still resolve to `display: flex`;
  - `.chat-empty.hidden` / `.chat-thread.hidden` resolve to `display: none`
    with specificity at least equal to the plain display rules.
  The test checks effective display rules, not just class membership, so it
  fails if the hide rule is removed or overridden again.

### Verification

- Confirmed the regression test fails when the hide rule is removed
  (temporarily reverted; test reported `null !== 'none'`), then restored.
- `node ralphman/tests/chat.test.js`: 14 passed, 0 failed.
- `node ralphman/tests/run-all.js`: 9/9 test files passed (all suites green).