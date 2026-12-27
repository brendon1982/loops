---
name: ui-design
description: The UI design language — tokens, shared component classes, and build playbooks. Read this BEFORE doing any UI work (building or changing a screen, list, dialog, form, button, or any user-facing surface) so new UI is cohesive with the existing screens.
---

# UI design language

This is how this app's UI is built: one design language, shared
components, and a set of playbooks for the common surfaces. Follow it
so new screens read as part of the same product instead of a slightly
different one. The goal is cohesion: the same concept should look the
same everywhere it appears.

Two reference docs carry the exhaustive detail; this skill is the
operating guide and points at them for depth:

- `docs/css-components.md` — every token and shared class, with the
  owns/caller-owns breakdown and a "when to use which" guide.
- `docs/client-side-conventions.md` — asset layout, load order, the
  500-line limit, test-split protocol.

Read those when you need the full contract. This skill is what you
need to build cohesively.

## The one rule above all rules

**Reach for a token or a shared class before writing a declaration.**
If you are about to type a hex colour, a border, a background, a
radius, or a focus style, stop and look for the token or component
class that already owns that concept. Hardcoding a value that a token
already provides is the single most common way UI drifts: it renders
identically today only by coincidence, and diverges the moment
someone updates the token. The whole point of the shared layer is that
a concept is declared once and consumed everywhere.

## The token palette (`base.css` `:root`)

Never hardcode these — always `var(--…)`.

Surfaces and text:
- `--bg` (`#14161a`) — the darkest page background; the recessed
  surface (inset cards, container wells, list scroll areas).
- `--panel` (`#1e2128`) — the raised surface; cards, panels, popovers.
- `--border` (`#333844`) — every border.
- `--text` (`#e6e8ec`) — primary text.
- `--muted` (`#9aa1ad`) — secondary/label text, hints, micro-headings.

Semantic colours:
- `--accent` (`#4f8cff`, blue) — primary action, focus, selection,
  links. The "do this" colour.
- `--danger` (`#e05555`, red) — destructive/stop, errors.
- `--warn` (`#e0a03c`, amber) — warnings, "modified" markers.
- `--ok` (`#43c06a`, green) — success, healthy.

Interaction states:
- `--hover-bg` (`#262b34`) — hover fill on rows/pills.
- `--selected-bg` / `--selected-border` — the selected treatment
  (lighter fill + accent border).

Chrome and specialty:
- `--tool-bg` (`#23282f`) — tool-call surfaces.
- `--assistant-accent` (`#d8a53f`) — assistant-role accent.
- `--overlay-bg` (`rgba(0,0,0,0.55)`) — dialog backdrop scrim.
- `--shadow-pop` — softer shadow for popovers/floating cards.
- `--shadow-dialog` — heavier shadow for centred dialogs.

The depth ladder (this is the cohesion logic, memorise it): the page
is `--bg`; panels/cards rest raised on `--panel`; a list of cards sits
in a recessed `--bg` well so the cards read as objects inside it. A
surface on `--panel` inside a `--bg` well and the same surface on a
bare `--bg` panel are two different depths — choose deliberately, and
be consistent within a screen.

## The structural shell (`layout.css`)

Every screen plugs into one fixed shell; you do not rebuild it. The
vertical stack is `body` (a `100vh` flex column) → `header` (the app
bar: `<h1>RalphMan</h1>` + an instance indicator) → `div.app` (a flex
row of `nav.side-nav` + `main`). `main` is the scroll region; every
view `<section>` lives inside it and is shown/hidden with the native
`hidden` attribute (`[hidden]{display:none!important}` — the one
legitimate `!important`, because an explicit `display` on a view would
otherwise override the attribute).

- **`nav.side-nav`** — the left rail of view buttons. Its buttons
  override the global button (transparent, left-aligned, icon + label);
  hover is `--hover-bg`, the current view is `.active`
  (`--selected-bg` + accent border).
- **`.view`** — the default two-pane screen grid:
  `grid-template-columns: 320px 1fr` (a left rail/list, a right panel).
  **`.view-single`** drops to one full-width column (settings, health,
  board, workspaces). **`.events-view`** is an even `1fr 1fr` split.
- **`.panel`** — the standard content surface: `--panel` bg, 1px
  `--border`, 8px radius, flex column, `min-height: 0`. Use it for
  every pane. **`.panel-header`** is the title + actions row
  (space-between, wraps on narrow widths); **`.panel-footer`** the
  bottom row; **`.btn-cluster`** the canonical flex row for grouping
  buttons inside a header (gap `0.5rem`, never depends on source
  whitespace).

The scroll contract is the load-bearing idiom: a fixed viewport, then
`min-height: 0` on every flex child that must scroll, then
`overflow-y: auto` at the scroll point. Pane-level scrolling is
`height: 100%; min-height: 0` + `overflow-y: auto` on the pane. Scroll
surfaces are already themed (thin scrollbars in `base.css`) — every one
looks consistent; do not restyle them.

## Shared component classes (`components.css`)

Each class owns ONE invariant. The **caller owns the deltas** (sizing,
font, layout extras) — that is the composition contract. Use the class
for what it owns; add only your surface's specifics beside it.

- **`.input-field`** — the shared form-control resting box + focus
  treatment (dark bg, border, radius, accent focus border). Every
  text/number/textarea field in the app. Caller owns width, font,
  resize, min-width. Composes with delta rules (e.g. a textarea that
  overrides padding) because the delta selector is more specific.
- **`.inset-card`** — the bordered card on the darker `--bg`: the
  recessed scroll surface (events threads, transcripts, log output,
  dialog sections). Caller owns flex/overflow sizing and gap.
- **`.container-well`** — the dark list container: a `--bg` box inside
  a panel so a list of cards scrolls in a distinct area. Caller owns
  nothing structural (a well is a well).
- **`.card-row`** (as `.item-list li.card-row`) — flips a list row from
  the horizontal `.item-list li` flex line to a vertical card stack.
  Exists once to out-specify `.item-list li`. Add `.cursor-default`
  when the row is not itself a click target.
- **`.interact-card`** (as `.item-list li.interact-card`) — the
  interactable card-row chrome: a clickable card resting light-on-dark
  inside a `.container-well`, hover signalled by an inset accent ring.
  **Interactable, not persistently selectable** — there is no
  `.selected` treatment. Combine with `.card-row` (both classes).
- **`.rail` / `.rail-pill` / `.rail-pill.selected`** — the slim
  wrapping row of pills that selects one item (iteration rails).
- **`.popover`** — the floating panel chrome anchored to a trigger
  (panel bg, border, radius, `--shadow-pop`). Caller owns positioning,
  width, z-index, scroll-cap.
- **`.tab-row` / `.tab` / `.tab.active`** — underlined content tabs;
  the active tab carries the content surface's `--bg` to connect to
  the panel below it.
- **`.status-line`** (+ `.error` / `.warning`) — the muted single-line
  message under a control; reserves its height so controls never jump.
- **`.severity-left-warning` / `-error` / `-ok`** (in `lists.css`) —
  the 3px coloured left edge for row severity. The modifier paints the
  colour; the bare class paints nothing.
- **`.focus-outline`** — the focus affordance for borderless controls
  (a dismiss button, a summary toggle) that have no border to accent.
- **`.item-stack`** — the two-line column (title over a sub-line), used
  by list rows that show a name over a date/detail.
- **`.item-list`** (in `lists.css`) — the base selectable-list idiom:
  horizontal selectable rows (`li`), the building block the card
  classes flip.

House style for selectors: no deeper than two levels, no
`!important`, never style an element owned by another component.

## The list taxonomy — pick the right kind

There are three distinct "list" concepts. Choosing the wrong one is
the most visible cohesion failure.

1. **Bare selectable rows** (`.item-list li`, no card class) — a
   horizontal flex row; selecting it persists a `.selected` state.
   Use for: the side nav, the chat list, simple pick-lists.
2. **Interactable cards** (`.container-well` + `.item-list li.card-row
   .interact-card`) — vertical cards stacked in a dark scroll well;
   clickable/interactable but NOT persistently selected (hover ring,
   no `.selected`). Use for: the durable events screen, health rows,
   workspace rows — anything that reads as a set of object-cards.
3. **Inset scroll surfaces** (`.inset-card`) — a bordered recessed
   pane for content that scrolls (a transcript, a thread, log output,
   a dialog section). Not a list of items; a single surface.

A card-row's chrome is composed: the row carries its **type class**
(e.g. `.events-row`, `.health-row`) for type-specific bits, plus the
shared `.card-row`/`.interact-card` for the shared card behaviour.
Resting shade follows the depth ladder: cards inside a `--bg` well rest
on `--panel`.

Two list-adjacent surfaces are **not** lists — do not reach for the
above when you mean these: a wrapping row of pills that selects one
item is an **iteration rail** (`.rail`/`.rail-pill`), and underlined
content switching is a **tab row** (`.tab-row`/`.tab`). Both are shared
component classes; see that section for their contracts.

## Playbooks

### Buttons
The global `button` baseline (forms.css) is **accent by default**:
`background: var(--accent); color: #fff; border: none; border-radius:
6px; padding: 0.4rem 0.8rem; font-size: 0.85rem; cursor: pointer`.
Hover is `filter: brightness(1.1)` — a brightness shift, never a
background swap. `:disabled` is `opacity: 0.5`. So the base button is
already the primary action; you only add a modifier for the exceptions:
- **Destructive / stop** → add `.danger` (paints `--danger`). Red is
  for delete/stop, never a neutral action. Warnings use `--warn`.
  A dismiss/close button is **not** danger — it is a neutral dismiss
  (an icon-only button, not a red one).
- **Icon-only** → add `.icon-only`: a fixed `1.75rem` square
  (inline-flex, centred, zero padding) so icon buttons match
  everywhere. They **require** `aria-label` + `title` (the svg is
  `aria-hidden`). Render the icon via the `html:` prop or the
  button-innerHTML pattern — **never** pass `icon()` output as a direct
  `h()` child (it renders as visible text; enforced by a semgrep rule).
- Group actions in a `.btn-cluster` inside the panel header.

**Icon buttons vs chrome-less icons — the hover rule.** There are two
distinct icon affordances and only one of them gets a hover effect:

- **ICON BUTTON** — a real `.icon-only` button. Hover is the standard
  button treatment MINUS any grey-out/brightness on the icon: forms.css
  neutralises the global `button:hover` brightness for
  `.icon-only` (`button.icon-only:hover { filter: none }`), so the
  accent/danger surface stays visible as the affordance and the icon
  itself never brightens or greys. Use for: board header toggles,
  dialog cluster buttons, system start/stop, chat header buttons.
- **CHROME-LESS ICON** — an icon with no button chrome (no
  background, no border). This is the ONE that gets the hover effect:
  muted at rest, lightening to `--text` on hover, with `filter: none`
  at rest and hover so the global brightness never touches it
  (the `.chat-row-menu-button` contract in chat.css; also
  `.board-card-flyout-button`, `.chat-attach-button`).

Full wording and the surface map live in `docs/css-components.md`
("Icon buttons vs chrome-less icons").

There is **no global `input`/`textarea`/`select` rule** — control
styling comes from the shared `.input-field` class or the
`<stylized-field>` component (below), never from a bare element rule.

### A selectable list
- Horizontal pick-list: `ul.item-list` of `li`. For a persistent
  selection, toggle `.selected`.
- Card list: wrap in `.container-well`; each row is
  `li.item-list li.card-row` plus `.interact-card` if interactable,
  plus a type class for its chrome. The events screen
  (`events-view.js`) and health (`health-view.js`) are the references.

### A chat / message thread
- The transcript pane is an `.inset-card` (`#chat-messages`). Messages
  are role-styled rows; the assistant role carries `--assistant-accent`.
  Status/thinking lines are `.status-line`.

### A scrollable inset panel / dialog section
- `.inset-card` for the recessed surface; `.board-dialog-section` for
  the board dialog variant. Caller owns flex/overflow.

### A dialog / popover
- Anchored menu/form: `.popover` (panel bg, `--shadow-pop`).
- Centred modal: a backdrop at `--overlay-bg` + `--shadow-dialog`.
  The board dialogs (`board-dialogs.css`) are the reference.

### A form field
- Prefer the **`<stylized-field>` web component** for any labelled
  field with a hint/subtext (settings, workspace forms). It owns the
  label + control + hint + example in shadow DOM, themed via its own
  sheet, with a baseline-tracked "modified" marker. Read its contract
  in `docs/css-components.md` ("The `<stylized-field>` component") and
  `ralphman/static/js/stylized-field.js`. Key invariant: the modified
  marker means **touched-and-different**, never a bare value drift —
  programmatic writes and `setBaseline` reset to pristine.
- For a bare field without the full component, use `.input-field`
  directly (the events/logs filter inputs, the board edit forms).

### A status / message line
- `.status-line` under a control; add `.error` / `.warning` to colour
  it. It reserves its height so the layout never jumps.

## Recurring visual idioms

These patterns recur across sheets; reuse them rather than inventing
near-variants (near-variants with slightly different sizes are exactly
how UI drifts).

- **Uppercase micro-heading** — the small label above a section or
  inside a card. One idiom, hand-duplicated in five sheets today (no
  shared class yet): `font-size: 0.68–0.7rem; color: var(--muted);
  text-transform: uppercase; letter-spacing: 0.04em`. Match it; do not
  introduce a new size or colour for it.
- **Corner radii** — three values, by role: **6px** for controls
  (buttons, inputs), **8px** for surfaces (panels, cards, wells),
  **999px** for full pills (status badges). Use these; do not invent a
  fourth.
- **Spacing** — two coexisting scales: a **rem scale** in chrome /
  layout / forms (`0.25 / 0.35 / 0.5 / 0.75 / 1 / 1.25rem`, with
  `gap: 0.5rem` ≈ 8px the dominant base gap) and a **px scale** in the
  dense board/chat detail views (`2 / 3 / 4 / 6 / 8 / 10px`, a 2px
  rhythm). Follow the scale of the sheet you are in; `0.5rem` (≈8px)
  is the practical default gap.
- **Type scale** (headings canonical in base.css): `h1` 1.25rem ·
  `h2` 1rem · `h3` 0.9rem (muted) · `h4` 0.85rem (muted). Body text
  clusters at `0.75rem` (smallest), `0.8rem` (default small), `0.85rem`
  (controls/labels/monospace). `0.68–0.7rem` is micro-heading/badge
  territory only.
- **Shadows** — only the two tokens: `--shadow-pop` for floating
  popovers/cards, `--shadow-dialog` for centred dialogs. Panels have
  **no shadow** — surface separation is a 1px `--border` only. The
  selection/focus ring is `box-shadow: inset 0 0 0 Npx var(--accent)`.

## Responsive posture — this is a fixed desktop shell

There are **no `@media` queries and no breakpoint system anywhere** in
the codebase. The app is a fixed desktop shell: flex for 1-D stacks and
toolbars, grid only for `.view` screen layouts and the settings form,
`min-height: 0` + `overflow-y: auto` for scrolling. Do **not** invent
responsive/mobile patterns that do not exist here. The only
width-tolerance affordance is `flex-wrap: wrap` on `.panel-header` /
`.btn-cluster`; rely on that rather than media queries.

## Where new CSS goes (stylesheet map)

Pages are assembled by `ralphman/server_support/index_render.py` from the skeletons
`static/index.html` (workspace server) and `static/control_plane.html`
(control plane); the `<link>` tags live in `static/partials/head.html`
and `static/partials/control_head.html`. Sheets are flat, single-class,
same specificity everywhere, so **later links win ties**. Load order
starts `base.css` → `components.css` (the shared layer, right after the
tokens) → `stylized-field.css` → `layout.css` → the per-area sheets.

- Compose new shared patterns into `components.css` first (it is the
  shared layer; `docs/css-components.md` is its reference).
- Otherwise add a per-view sheet named after the screen
  (`board-*.css`, `chat-*.css`) and link it in the right group position
  in the relevant head partial. The head partials are the only place to
  add or reorder a sheet.
- **No hardcoded hex outside `base.css`.** The palette belongs to
  `base.css`'s `:root` tokens; a JS test (`css-components.test.js`)
  fails on any hex literal in any other sheet (with a small shrinking
  legacy exemption list — do not add to it). Reach for a token.

## Shadow DOM / `::part` gotchas (learned the hard way)

The `<stylized-field>` component renders its parts inside shadow DOM
and exposes them via `part=` attributes styled from the outer sheet
with `::part(...)`. Two failures to avoid:
- Every exposed part must actually carry its `part` attribute
  (`control.setAttribute("part", "control")`), or the `::part()` rules
  silently no-op and the element falls back to raw UA styling.
- A dynamically-built child must be inserted at its `<slot>` position,
  not `appendChild`-ed to the shadow root, or it paints at the end
  instead of where the slot sits.
When adding a part to a web component, set both the `part` attribute
and the slot placement, and add a structural test.

## The migration lesson (do not repeat it)

A past refactor moved styling into shared classes and left CSS
comments saying an element "carries the shared `.input-field` class" —
but the JS builder never applied the class, so the element rendered
with raw browser styling. **If a CSS comment claims an element carries
a shared class, the builder/partial must actually apply it.** When you
move styling onto a shared class, update the builder in the same change
and add a structural test asserting the class is present. The fake-DOM
test harness checks structure, not computed styles — so class presence
is the assertion that catches this class of bug.

## Verifying UI work

- The fake-DOM test harness cannot check computed styles or rendered
  geometry. Assert **structure**: the right classes on the right
  elements, the right nesting, the `part`/slot placement. That is what
  catches regression.
- For a visual check, boot an **isolated** instance — never the live
  server, never the default data dir: `--data-dir <temp>`,
  `--instance <name>`, or a static file server. Kill any server you
  spawn by exact PID. See `docs/data-dir-ownership.md` and AGENTS.md.
- Run the full suite before completing: `python run_tests.py`
  (parallel; includes ruff + semgrep gates and the JS suite).

## Where things live

- Tokens: `ralphman/static/css/base.css` (`:root`).
- Shared component classes: `ralphman/static/css/components.css`.
- List/selectable/severity idiom: `ralphman/static/css/lists.css`.
- The `<stylized-field>` component: `ralphman/static/js/stylized-field.js`
  + `ralphman/static/css/stylized-field.css`.
- Icon helper: `ralphman/static/js/icons.js`.
- Full reference: `docs/css-components.md`, `docs/client-side-conventions.md`.