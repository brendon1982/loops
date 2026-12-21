# CSS: tokens and shared component classes

How the shared CSS layer works: the `:root` palette tokens in
`ralphman/static/css/base.css` and the pattern classes in
`ralphman/static/css/components.css`. The goal of the layer: a new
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
| `--hover-bg-bright` | One shade brighter, for surfaces whose *resting* background is already `--hover-bg` (the events list rows): a standard hover would be invisible, so those hover with this. |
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

### `.severity-left-warning` / `-error` / `-ok`

The 3px coloured left-border idiom marking a row as needing attention
(warning/error/ok log events, dead-letter rows, stale health rows).
The invariant: attention severity is signalled by one shared left-edge
width, with per-surface colour modifiers.

- **Caller owns**: which modifier a row carries (for its own
  severity). `.severity-left-*` alone paints no colour — the width is
  the shared part.

### `.card-row` (+ `.cursor-default`)

A selectable list row that reads as a card (vertical stack) instead of
the shared `.item-list li` horizontal flex row. This selector exists
ONCE, as `.item-list li.card-row`, to out-specify `.item-list li`
(0,1,1) for the display flip — a bare `.card-row` (0,1,0) loses the
cascade and the row collapses back into a flex line.

- **Owns**: the display flip and the pointer cursor (the
  `.cursor-default` opt-out for rows whose buttons are the click
  targets).
- **Caller owns**: the card chrome (background, border, padding)
  beside its type class.

### `.focus-outline`

The focus affordance for borderless controls (a dismiss button, a
summary toggle): with no border to accent, the standard focus idiom
has nothing to recolour, so these carry a small accent outline
(`--accent`, offset 2px). Kept in one place so the variant is
deliberate, not scattered.

## When to use which

```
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
  card rather than a row?                 -> .card-row (+ type class
                                           for its card chrome)
Is it a borderless control that needs a
  visible focus state?                    -> .focus-outline
```

Three surfaces that are easy to confuse:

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

## Deliberate scoped exceptions

Kept as-is on purpose; do not "fix" these toward the shared layer
without re-reading the rationale.

- **Lightbox overlay darkness** — the image lightbox
  (`chat-attachments.css`) uses `rgba(0, 0, 0, 0.7)` instead of
  `--overlay-bg` (0.55): the lightbox shows one image at original size
  and needs a darker scrim so the image itself is the bright point.
  The dimness is the point, so it stays a scoped literal.
- **`--hover-bg-bright` hover** — a kept brighter hover rather than
  folding back into the single hover shade: the events rows rest on
  `--hover-bg`, so they need a distinct step-up shade (see the token
  table). It is a token, not a hardcoded value — the exception is the
  existence of two hover shades, justified by the resting-shade clash.
- **Legacy `#fff` literals** — `forms.css` (form button text) and
  `chat.css` (queued badge) still hold white text-on-accent literals;
  they are listed in `tests/css-components.test.js`'s exemption set so
  nothing new re-hardcodes and the list only shrinks.