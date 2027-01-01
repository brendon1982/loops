# CSS: tokens and shared component classes

How the shared CSS layer works: the `:root` palette tokens in
`src/ralphman/static/css/base.css` and the pattern classes in
`src/ralphman/static/css/components.css`. The goal of the layer: a new
surface can be styled using only tokens and component classes, without
grepping for precedent. The stylesheets' load order and the file-split
rules live in `docs/client-side-conventions.md`; this doc covers what
each token and class owns and when to reach for which.

The house style, stated in both shared files: selectors no deeper than
two levels, no `!important` (the one sanctioned exception is the
`[hidden]` rule in `base.css`, which must beat component `display`
declarations), and no styling of elements owned by another component.
Every colour comes from a `base.css` token — `tests/css-components.test.js`
fails on hex literals in any other sheet (the legacy `#fff` exemptions
in `forms.css`/`chat.css` are listed there so the list can only shrink).

## Tokens (base.css `:root`)

All tokens are private to this doc's consumers by convention: a view
sheet references them, it never redefines or hardcodes their values.

### Palette — surfaces and text

| Token | Role |
| --- | --- |
| `--bg` | Page background; the "content surface" shade inside cards/popovers (inset cards, active tab, lightbox-free inputs). |
| `--panel` | Raised surface: dialog panels, popover bodies, scrollbar track. |
| `--border` | The one border shade everywhere. |
| `--text` | Primary text. |
| `--muted` | Secondary text: meta lines, inactive tabs/pills, status-line default. |
| `--accent` | The interactive accent: focus borders, selected pills, focus outlines. |

### Semantic colours

`--danger` / `--warn` / `--ok` — severity colours for status lines
(`.status-line.error` / `.warning`), severity left edges
(`.severity-left-*`), and any needs-attention affordance. Reach for
these instead of inventing a red/amber/green.

### Interaction states

| Token | Role |
| --- | --- |
| `--hover-bg` | The standard hover shade for rows and controls. |
| `--selected-bg` / `--selected-border` | The selected pair: selected rail pill background, user chat bubbles (border). |

### Chrome and specialty

| Token | Role |
| --- | --- |
| `--tool-bg` | The tool-bubble / log-detail shade in the chat and runs views. |
| `--assistant-accent` | The assistant-role accent (log-event model line in the runs view). |

### Overlay, shadow, focus

| Token | Role |
| --- | --- |
| `--overlay-bg` | Dialog backdrop dim (board/goal dialogs). |
| `--shadow-pop` | The soft shadow for floating surfaces that sit one layer above a panel: popovers, menu cards. |
| `--shadow-dialog` | The heavier shadow for centred dialogs. |

Focus is not a colour token: the idiom is `--accent`. A bordered
control recolours its border on focus (`.input-field:focus`); a
borderless control carries a small accent outline instead
(`.focus-outline:focus`). There is deliberately no separate focus
colour.

## Component classes (components.css)

Each class centralizes one invariant; what follows is the ownership
split — what the class OWNS, and what the caller OWNS. Add a new
surface by composing these, not by restating their declarations.

### `.input-field`

The shared form-control block: every text/number/textarea field reads
alike.

- **Owns**: the resting box (background, border, radius, padding) and
  the focus treatment (accent border, no default outline).
- **Caller owns**: sizing (width/max-width), type metrics (font),
  layout extras (`resize`, `min-width`).

### `.inset-card`

The scrollable inset surface: a bordered card on the darker page
background (`--bg`), used for events threads, transcript panes, log
output, dialog sections.

- **Owns**: the box chrome only (background, border, radius, padding).
- **Caller owns**: the flex/overflow sizing and gap rhythm, which vary
  by surface.

### `.rail` family — `.rail`, `.rail-pill`, `.rail-pill.selected`

The slim horizontal, wrapping row of pills that selects one iteration
(runs view, board goal dialog, subagents dialog).

- **`.rail` owns**: the row layout (flex, wrap, gap).
- **`.rail-pill` owns**: its resting chrome, hover affordance
  (`--hover-bg`), and selected treatment (`--selected-bg` + accent
  border).
- **Caller owns**: nothing structural — a rail is the whole row.

### `.popover`

The floating panel chrome anchored to a trigger button (the ask-agent
menu, the inline edit form). The invariant: popovers read as one layer
above the panel they float over.

- **Owns**: panel background (`--panel`), border, radius, and the soft
  pop shadow (`--shadow-pop`).
- **Caller owns**: positioning offsets, width, `z-index`, and the
  scroll-cap strategy (`max-height` + overflow) for its content.

### `.tab-row` / `.tab` / `.tab.active`

The underlined content tabs (board dialogs). The invariant: the active
tab connects to the content below it by carrying the content surface's
background (`--bg`) while keeping its border; inactive tabs stay
transparent and muted.

- **`.tab-row` owns**: the row's non-shrinking flex layout (a chrome
  row must never be compressed below its natural height).
- **`.tab` owns**: the tab's chrome and the active treatment.
- **Caller owns**: margins.

### `.status-line` (+ `.error` / `.warning` modifiers)

The muted single-line message under a control. The invariant: one
quiet line — muted, small, always reserving its height (`min-height`)
so controls never jump — that colour-modifiers promote.

- **Owns**: margin, font-size, muted colour, height reservation, and
  the `.error`/`.warning` colour promotion.
- **Caller owns**: margins specific to its surface.

A `.status-line` is a *secondary* channel: a user-actionable failure
also toasts. When to use lines vs. toasts: `docs/error-surfacing.md`.

### `.severity-left-warning` / `-error` / `-ok`

The 3px coloured left-border idiom marking a row as needing attention
(warning/error/ok log events, dead-letter rows, stale health rows).
The invariant: attention severity is signalled by one shared left-edge
width, with per-surface colour modifiers.

- **Caller owns**: which modifier a row carries (for its own
  severity). `.severity-left-*` alone paints no colour — the width is
  the shared part.

### The interactable card: `.container-well` + `.card-row` + `.interact-card`

The interactable-card idiom: clickable card rows that do **not**
persist a selected state (the rows are *interactable*, not
*selectable* — no `.selected` treatment). Three classes compose; each
owns one layer.

- **`.container-well`** — the dark list container. Owns the well
  chrome (`--bg` background, border, radius, padding) *and* the
  flex-column sizing that fills the remaining height, so card lists
  scroll inside a distinct dark area instead of bare on the panel.
  The caller owns nothing structural — a well is a well.
- **`.card-row`** — the display flip and cursor. This selector exists
  ONCE, as `.item-list li.card-row`, to out-specify `.item-list li`
  (0,1,1) for the flip from the shared horizontal flex row to a
  vertical card stack — a bare `.card-row` (0,1,0) loses the cascade
  and the row collapses back into a flex line. Owns the display flip
  and the pointer cursor; the `.cursor-default` opt-out is for rows
  that are not click targets (their buttons are). The caller owns the
  card chrome beside its type class — unless it composes
  `.interact-card`, which already carries the chrome.
- **`.interact-card`** — the interactable card chrome. Rests
  light-on-dark (`--panel`) inside the well and signals hover with an
  inset accent ring, because the shared `.item-list li:hover`
  background would match the card's own. Like `.card-row`, it exists
  ONCE (`.item-list li.interact-card`) to out-specify `.item-list li`;
  display and cursor still come from `.card-row`, so the caller adds
  both classes. Owns the chrome (background, border, radius,
  padding, row gap) and the ring hover. The caller owns the row
  content and any per-row severity edge (`.severity-left-*`).

Used by the workspaces screen (workspace cards), the events queue and
dead-letter lists, and the health cards. Cards that are not the click
target themselves (health rows act through their buttons) carry
`.cursor-default` instead of `.interact-card`.

Well lists default to a wrapping card grid (`.container-well
.item-list` in lists.css): as many cards per row as fit, wrapping to
new rows. The events screen overrides this to a vertical stack — one
full-width card per row (`.events-view .container-well .item-list {
display: block; }`, scoped so the workspaces and health grids keep
wrapping); the stack spacing comes from `.interact-card`'s
`margin-bottom`, since the flex `gap` does not apply to a block
container.

### `.focus-outline`

The focus affordance for borderless controls (a dismiss button, a
summary toggle): with no border to accent, the standard focus idiom
has nothing to recolour, so these carry a small accent outline
(`--accent`, offset 2px). Kept in one place so the variant is
deliberate, not scattered.

## Icon buttons vs chrome-less icons — the hover rule

There are two distinct icon affordances and only one of them gets a
hover effect. The rule, shared by the ui-design skill (Buttons
playbook) and this doc:

- **ICON BUTTON** — a real button carrying `.icon-only` (the fixed
  `1.75rem` square from `forms.css`). Hover is the standard button
  treatment MINUS any grey-out/brightness on the icon itself: the
  global `button:hover { filter: brightness(1.1) }` is neutralised for
  these via `button.icon-only:hover { filter: none }` in `forms.css`,
  so the accent (or danger) surface stays visible as the affordance
  and the icon never brightens or greys. Surfaces that use it: board
  header toggles, dialog cluster buttons, system start/stop,
  chat header buttons, the workspaces row actions, the events/health/
  logs/prompts/settings refresh buttons.
- **CHROME-LESS ICON** — an icon with no button chrome: no
  background, no border, `filter: none` at rest AND on hover, muted
  at rest, lightening to `--text` on hover. This is the one that gets
  the hover effect (the colour lightening, never a brightness
  shift). Surfaces that use it: `.chat-row-menu-button` (the chat
  row three-dots), `.chat-attach-button`, `.chat-attachment-remove`,
  `.board-card-flyout-button`,
  `.workspace-switcher-trigger`.

`filter` and `color` are independent properties, so a chrome-less
icon that also carries `.icon-only` (e.g. `.chat-row-menu-button`,
`.board-card-flyout-button` keep the class for sizing) still gets its
colour lightening — the shared `filter: none` only removes the
brightness shift.

## The `<stylized-field>` component

One complete form field: label, themed control, prose hint, and an
optional example line, all inside the element's shadow DOM. Form
fields that want the modified marker (the workspace form, the
settings screen) are `<stylized-field>` elements; the old in-place
pattern — an `.input-field` input with a form-scoped `.modified`
rule plus a `.hint::after` suffix — is retired (the settings sheet's
`.settings-form .modified` rules are gone; forms.css and
workspace.css hold no marker CSS of their own).

### What the component owns

- **The field package**: the shadow DOM (label, control, hint,
  example) styled by `stylized-field.css` — loaded by both page
  assemblies after `components.css` — through `::part()` selectors
  (`label`, `control`, `hint`, `example`) plus the host. The control
  box restates the shared `.input-field` idiom with the same
  `base.css` tokens, because a class cannot cross the shadow
  boundary.
- **The modified marker**: when the value drifts from the stored
  baseline the element toggles the `modified` class on its host; the
  marker is pure CSS — a warn-coloured outline on the control and a
  warn "• modified" suffix on the hint. The words "modified" never
  land in the light DOM.
- **The error state**: `setError(message)` toggles the `invalid` class
  and shows the message in the hint slot in place of the field's own
  hint; the next user input on the control (or an explicit
  `clearError()`) restores the hint verbatim. `error` reads the
  displayed message. The sheet paints a danger-coloured outline and
  suppresses the marker's hint suffix — the invalid rules follow the
  marker rules at equal-or-higher specificity, so an invalid field
  never shows the marker. The component only presents: validation is
  the form code's job.
- **The control and the value API**: `kind` (text | number |
  checkbox | select | textarea) picks the control; `value`
  getter/setter reads/writes it (checkbox → boolean via explicit
  coercion, select → the option value), and `control` exposes the
  inner element for listeners and direct reads.
- **Baseline tracking**: the baseline is set via the `baseline`
  attribute or `setBaseline(value)`; forms load real values after
  construction and call `setBaseline` with the built-in defaults,
  so the marker reflects drift from the defaults, not from a blank
  field. Comparison semantics are per kind: text/textarea/select
  compare trimmed strings; number compares numerically (empty means
  0); checkbox compares booleans (engine-independent coercion).
- **Configuration**: light-DOM attributes (`label`, `hint`,
  `example`, `kind`, `placeholder`, `baseline`, pass-through control
  attributes `type`/`min`/`max`/`step`/`autocomplete`/`rows`, and
  `options` for a select — a JSON array of option strings or
  `[value, label]` pairs, or a newline-separated list).

## When to use which

```
Is it a form field with a modified marker? -> <stylized-field>
Is it a text/number field?                -> .input-field
Is it a scrollable inset area?            -> .inset-card
Does it select one of many items in a
  compact row?                            -> .rail + .rail-pill
Does it float above a panel from a
  trigger button?                         -> .popover
Does it switch the content shown below
  it in a dialog?                         -> .tab-row + .tab
Is it one quiet message under a control?  -> .status-line
Does a row need attention?                -> .severity-left-<sev>
Is it a list row that should read as a
  card?                                   -> .card-row (+ .interact-
                                           card's chrome inside a
                                           .container-well, or a type
                                           class for its own chrome)
Is it a borderless control that needs a
  visible focus state?                    -> .focus-outline
```

Surfaces that are easy to confuse:

- **`.inset-card` vs a dialog panel vs a `.popover`** — depth ladder:
  the page is `--bg`; an inset card sits *on* the page (inset surfaces
  read as content wells); a dialog panel is `--panel` +
  `--shadow-dialog`, a raised window; a popover is `--panel` +
  `--shadow-pop`, a small raised menu floating over whatever it
  anchors to.
- **`.rail-pill` vs `.tab`** — a pill selects *data* (an iteration) and
  keeps its border on every state; a tab selects *a view below it* and
  only the active tab carries the content background.
- **`.card-row` vs `.rail`** — a card row is a vertical list item
  (`.item-list` context, own chrome per type); a rail is a compact
  horizontal selector strip.
- **Interactable card vs a bare `.item-list` row vs `.inset-card`** —
  the interactable-card trio is for clickable card rows inside a dark
  well (workspaces, events, health): the row itself is the click
  target and hover is the only state. A bare selectable `.item-list`
  row keeps the horizontal row idiom (side nav, chat list, run list)
  — no card chrome, no well. An `.inset-card` is a large scrollable
  surface (a transcript pane, a log output), not a clickable row.

## Deliberate scoped exceptions

Kept as-is on purpose; do not "fix" these toward the shared layer
without re-reading the rationale.

- **Lightbox overlay darkness** — the image lightbox
  (`chat-attachments.css`) uses `rgba(0, 0, 0, 0.7)` instead of
  `--overlay-bg` (0.55): the lightbox shows one image at original size
  and needs a darker scrim so the image itself is the bright point.
  The dimness is the point, so it stays a scoped literal.
- **Legacy `#fff` literals** — `forms.css` (form button text) and
  `chat.css` (queued badge) still hold white text-on-accent literals;
  they are listed in `tests/css-components.test.js`'s exemption set so
  nothing new re-hardcodes and the list only shrinks.