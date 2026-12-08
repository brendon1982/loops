# Goal

Reorganize the RalphMan CSS from a layer-based split into a
component-based split: break `components.css` into small per-component
files, fold the per-view rules out of `layout.css`, and keep `base.css` as
the single source of design tokens.

## Background (already investigated — do not re-investigate)

Current CSS files in `ralphman/static/css/`:

- `base.css` (26 lines) — `:root` design tokens, reset, typography,
  `.hidden` rule. Keep as-is (the `.hidden` rule is handled by goal 127).
- `layout.css` (192 lines) — header, `.app`, `nav.side-nav`, `main`,
  `.view` grid, plus per-view rules that should move out: `#feeder-view`,
  `#current-loop-view`, `#settings-view`, `.settings-form`,
  `.current-loop-body`, `.current-loop-file`, `#current-loop-message`,
  `#settings-message`, `.run-detail-body`, `.iteration-detail-body`.
- `components.css` (350 lines) — a mix of chat, modal, list, form and
  status styles that is now too large to scan.

`index.html` links the three files in `<head>`. There is no build step;
multiple `<link>` tags are fine. Note: if goal 132 (server-side HTML
partials) has already run, the stylesheet links live in
`static/partials/head.html` instead of `index.html` — update whichever file
holds the `<head>`.

## Required changes

1. **New CSS files in `ralphman/static/css/`** (split `components.css`):
   - `lists.css` — `.item-list`, `.selected`, `.meta`, `.empty` styles.
   - `chat.css` — `.chat-list-panel`, `.chat-panel`, `.chat-empty`,
     `.chat-thread`, `.chat-messages`, `.chat-composer` and related rules.
   - `modal.css` — `.modal-overlay`, `.modal`, `.modal-message`,
     `.modal-actions`.
   - `forms.css` — `.settings-form` and input/textarea styling (moved from
     `layout.css`).
   - `status.css` — `.status`, `.running`/`.stopped` colors, and the
     `#current-loop-message` / `#settings-message` rules (moved from
     `layout.css`; if goal 128 has run, key these off `[data-status]` and
     the `.message` classes instead of IDs).
2. **`layout.css`** — keep only page chrome: header, `.app`, `nav.side-nav`,
   `main`, the `.view` grid, and the shared `.panel`/`.panel-header`/
   `.panel-footer` rules. Move `.run-detail-body` /
   `.iteration-detail-body` into the file for the component that owns them
   (e.g. `lists.css` or a `runs.css` if that is cleaner).
3. **`base.css`** — unchanged apart from whatever goal 127 requires; it
   remains the only file defining `:root` tokens.
4. **`<head>`** — replace the three `<link>` tags with one per final CSS
   file, ordered: base, layout, then components (lists, chat, modal,
   forms, status).
5. **Header comment** in each CSS file: one line naming the component and
   the rule of thumb — selectors no deeper than two levels, no
   `!important`, no styling of elements owned by other components.

## Acceptance criteria

- `cd ralphman && node tests/run-all.js` passes.
- `cd ralphman && python -m unittest discover -s tests -p "test_*.py"` passes.
- No CSS file exceeds ~120 lines; `components.css` no longer exists.
- Every rule from the old `layout.css` and `components.css` exists exactly
  once in the new files (diff the concatenated old vs. new CSS to verify
  nothing was dropped or duplicated).
- `:root` tokens are defined only in `base.css`.
- The UI renders identically in a browser (spot-check each view: goals,
  chat, feeder, current loop, settings, logs, and the confirm modal).
