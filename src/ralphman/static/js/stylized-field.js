"use strict";

// <stylized-field> — one complete form field package: label, themed
// control, prose hint, and an optional example line, all inside the
// element's shadow DOM, plus a baseline-tracked "modified" marker.
//
// Layout by kind: every kind stacks (label block, control beneath,
// hint below). kind="checkbox" instead keeps the control and its
// label inline on one row — box first, label after: configure() adds
// a `checkbox` class to the label row and moves the control before
// the label. The row's top margin drops it onto the control line a
// stacked kind's control occupies, so the checkbox's control box —
// and its center — aligns with neighbouring inputs' in the grid row.
//
// The marker is the standard form effect: when the current value
// drifts from the stored baseline, the control gains a warn-coloured
// outline and the hint gains a "• modified" suffix.
// The marker is pure CSS + a host class (see css/stylized-field.css) —
// the words "modified" never appear in the light DOM.
//
// The error state is the field's more urgent signal: setError(message)
// carries the host's `invalid` class and swaps the hint slot's
// content to the message, while the sheet puts a danger-coloured
// outline on the control. A real input/change on the control clears it
// (the form code may also clear it explicitly); clearing restores the
// field's own hint text verbatim. Precedence: while invalid, the
// modified presentation stands down — the invalid rules outrank the
// marker rules in the sheet regardless of the class combination.
//
// Light-DOM configuration (attributes; also settable as properties
// where natural):
//   label        the field label
//   hint         the prose hint under the control
//   example      an optional example line (muted monospace)
//   kind         text | number | checkbox | select | textarea
//                (default text) — picks the control element and the
//                comparison semantics (see below)
//   placeholder, and pass-through control attributes: type, min, max,
//   step, autocomplete, rows
//   options      select only: a JSON array of option strings or
//                [value, label] pairs, or a newline-separated list
//   value        the initial value, applied BEFORE the baseline
//                (baseline attribute or first write) is taken; a field
//                created blank and loaded later uses setBaseline
//                instead
//
// Configuration order: in a browser the constructor reads all of the
// above (attributes are present at upgrade). The fake test harness
// constructs the class before attributes are attached, so the tests
// build the instance, transplant the parsed attributes, and call
// configure() — the component's public seam, which builds nothing
// until it has actually seen a configuration attribute (an
// attribute-blind construct never builds, so a real build never
// carries a throwaway control). A field whose upgrade happens with no
// document available yet (the harness's buildDom walk) defers the same
// way: configure() builds nothing until an owner document exists.
//
// The inner control is exposed for forms to read/write and listen on:
//   value        getter/setter — checkbox reads/writes `checked`,
//                select reads/writes the option value, else `value`
//   control      the inner control element itself
//   error        the currently displayed error message ("" when the
//                field is not in the error state)
//   modified     whether the field currently shows the marker
//   setError(message)  enter the error state with `message`
//   clearError()       leave the error state, restoring the hint
//
// The error state is presentation only: the component displays
// whatever message it is handed and clears on the next user input on
// the control. Validation belongs to the form code.
//
// Baseline + modified tracking: the baseline is set at construction
// (baseline attribute/property) and via setBaseline(value). On input/
// change the current value is compared against the baseline with
// per-kind semantics — text/textarea/select: trimmed string compare;
// number: numeric compare, empty means 0 (matching settings.js, where
// a blank numeric field reads as 0 rather than modified); checkbox:
// boolean compare (explicit string coercion, engine-independent) —
// and the host's `modified` class toggled.
//
// Invariant: the modified marker means TOUCHED-AND-DIFFERENT from the
// baseline, never merely a value drift. A field starts pristine; only a
// real input/change on the inner control marks it touched. Programmatic
// writes (set value) and setBaseline reset to pristine, so a form
// loading saved values — or re-arming a baseline after a save — never
// flashes marks, even when the value differs from the baseline. This is
// why loading Settings (or a workspace record) does not mark every
// non-default field orange: the values arrived by a programmatic write,
// not by the user touching the control.

const STYLIZED_FIELD_TEMPLATE = `
<style>
  :host { display: block; }
  [hidden] { display: none !important; }
  label { display: block; }
  .hint { display: block; }
  .hint-example { display: block; }
  /* Every kind stacks: the label block and the control beneath it.
     The template's label row holds the control and (for the stacked
     kinds) the label; configure() places the built control. For the
     stacked kinds the row is a transparent box (display: contents),
     so the control flows beneath the label block and the outer
     sheet's ::part(label)/::part(control) rules keep owning their
     spacing. */
  /* Controls size border-box: the outer sheet's width rules
     (::part(control)) set width: 100%, and the UA default
     content-box would add padding + border on top, overflowing the
     grid column by that much. */
  .control { box-sizing: border-box; }
  .label-row { display: contents; }
  /* kind="checkbox" turns the row into the control line: a flex row
     with the box first, the label after. The top margin drops the row
     onto the line a stacked kind's control occupies (label footprint
     plus the box-vs-input center correction), so the box's center
     meets the neighbouring inputs' in the grid row. */
  .label-row.checkbox {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    margin-top: 1.5425rem;
  }
  /* The label beside the box keeps the outer sheet's ::part(label)
     typography; here it flows inline next to the box. */
  .label-row.checkbox label {
    display: inline;
    margin-bottom: 0;
  }
  /* The checkbox control sizes to its native box: the outer sheet's
     width rules (settings, workspaces) target ::part(control), and an
     outer-tree ::part() rule outranks this shadow rule for the same
     property regardless of specificity — the flag is what wins the
     cascade, keeping the box at its native size as a flex item. */
  .label-row.checkbox input[type="checkbox"] { width: auto !important; }
</style>
<div class="label-row" part="label-row">
  <label part="label"></label>
</div>
<span part="hint" class="hint" hidden></span>
<span part="example" class="hint-example" hidden></span>
`;

class StylizedFieldElement extends HTMLElement {
    constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    // Static, trusted markup (no user data interpolated); dom.js is
    // loaded before this file, so setTemplate is available here.
    setTemplate(root, STYLIZED_FIELD_TEMPLATE);
    this._label = root.querySelector("label");
    // The shadow label row (label; configure() places the built
    // control): `display: contents` for every kind (a transparent box
    // — the control flows beneath the label block), flex row once the
    // `checkbox` class is added.
    this._labelRow = root.querySelector(".label-row");
    this._hint = root.querySelector(".hint");
    this._example = root.querySelector(".hint-example");

    // The baseline and the last evaluated state.
    this._baselineRaw = undefined;   // normalized baseline value
    this._hasBaseline = false;
    this._modified = false;
    // Pristine/touched tracking — the marker means touched AND
    // different from the baseline; programmatic writes and setBaseline
    // reset to pristine (see the module docstring's invariant).
    this._touched = false;

    // The error state: the host `invalid` class plus the message the
    // hint slot shows in place of the field's own hint. The hint text
    // is read at configure() time and kept here so clearing restores
    // it verbatim (the hint slot's text is the only place the message
    // lives — nothing of the error reaches the light DOM).
    this._error = "";
    this._hintText = "";   // filled in by configure() from the attribute

    // In a browser the configuration attributes are present at
    // construction, so configure() runs here, builds, and _built
    // latches: the field is built once. The fake test harness
    // constructs the class before any attributes are attached (its
    // upgrade swaps node identity afterwards), so the tests call
    // configure() again once the attributes are transplanted — an
    // attribute-blind construct builds nothing, and the real build
    // waits for that call.
    this.configure();
  }

  // Reads the light-DOM configuration attributes and builds the field
  // package from them. Safe to call again after a document-blind or
  // attribute-blind construction (the harness seam): the latch only
  // sticks when a call actually built from seen configuration — an
  // attribute-blind construct never builds, and the real build waits
  // for the documented post-attribute configure() call — so a field
  // never carries a control it was not configured with.
  configure() {
    if (this._built) return;

    // Both deferral reasons leave the field reconfigurable for the
    // documented post-attribute call: no configuration attribute seen
    // yet, or no document to build against.
    if (!this._sawConfigAttr()) return;
    const doc = this._ownerDocument || document;
    if (!doc || typeof doc.createElement !== "function") return;

    const kindAttr = this.getAttribute("kind") || "text";
    const kind = kindAttr === "number" || kindAttr === "checkbox" ||
      kindAttr === "select" || kindAttr === "textarea" ? kindAttr : "text";
    this._kind = kind;
    if (kind === "checkbox") {
      // The checkbox class turns the row into the flex control line
      // (box first, label after) and applies the top margin that
      // aligns it with the neighbouring inputs' control line (the
      // shadow CSS above).
      this._labelRow.classList.add("checkbox");
    }
    const passThrough = ["type", "min", "max", "step", "autocomplete",
      "rows", "placeholder"];
    const passthrough = {};
    for (const attr of passThrough) {
      const value = this.getAttribute(attr);
      if (value !== null) passthrough[attr] = value;
    }

    // Build the control for this kind against the element's owner
    // document (the fake test harness installs its document before
    // upgrading; a browser always has one).
    const control = this._buildControl(doc, kind);
    control.classList.add("control");
    // The stylesheet's theming rules target ::part(control) (background,
    // border, focus ring, modified outline), so the control must expose
    // the part name like the template's label/hint/example spans do.
    control.setAttribute("part", "control");
    for (const [attr, value] of Object.entries(passthrough)) {
      control.setAttribute(attr, value);
    }
    // Input and change are the only places the user interacts with the
    // control, so they are the only places that mark the field touched,
    // clear a displayed error, and re-evaluate the marker: input covers
    // typing, change covers select/checkbox/blur-commit.
    control.addEventListener("input", () => {
      this._touched = true;
      this._clearErrorState();
      this._evaluate();
    });
    control.addEventListener("change", () => {
      this._touched = true;
      this._clearErrorState();
      this._evaluate();
    });
    // Place the control inside the row — first for a checkbox (the
    // flex row shows the box first, then the row's label), after the
    // row's label for the stacked kinds (the transparent row lets the
    // control flow beneath the label block). The control is a direct
    // shadow child either way, so its position comes from plain DOM
    // placement — no slot assignment. The hint/example stay the root's
    // last children.
    if (kind === "checkbox") {
      this._labelRow.insertBefore(control, this._label);
    } else {
      this._labelRow.insertBefore(control, this._label.nextSibling);
    }
    this._control = control;

    // The initial value (from markup) lands before any baseline is
    // taken, so a field with both a value and a baseline starts
    // unmarked.
    const initialValue = this.getAttribute("value");
    if (initialValue !== null) this._writeControl(initialValue);

    // Label / hint / example from attributes.
    const labelText = this.getAttribute("label");
    if (labelText) this._label.textContent = labelText;
    // The error state restores the field's own hint verbatim, so the
    // hint is cached here rather than re-read from the slot.
    this._hintText = this.getAttribute("hint") || "";
    const hintText = this.getAttribute("hint");
    if (hintText) {
      this._hint.textContent = hintText;
      this._hint.hidden = false;
    }
    const exampleText = this.getAttribute("example");
    if (exampleText) {
      this._example.textContent = exampleText;
      this._example.hidden = false;
    }

    // An initial baseline may arrive with the markup; later loads go
    // through setBaseline().
    const initialBaseline = this.getAttribute("baseline");
    if (initialBaseline !== null) this.setBaseline(initialBaseline);

    // The build is complete: latch so a later call never rebuilds.
    this._built = true;
  }


  // True when any configuration attribute is present.
  _sawConfigAttr() {
    const names = ["kind", "label", "hint", "example", "baseline",
      "value", "type", "min", "max", "step", "autocomplete", "rows",
      "placeholder", "options"];
    for (const name of names) {
      if (this.getAttribute(name) !== null) return true;
    }
    return false;
  }

  // Builds the inner control element for the kind: a checkbox input,
  // textarea, select (options from the `options` attribute — a JSON
  // array of option strings or [value, label] pairs, or a
  // newline-separated list), or a text/number input.
  // Pass-through attributes are applied by the caller.
  _buildControl(doc, kind) {
    let control;
    if (kind === "checkbox") {
      control = doc.createElement("input");
      control.setAttribute("type", "checkbox");
    } else if (kind === "textarea") {
      control = doc.createElement("textarea");
    } else if (kind === "select") {
      control = doc.createElement("select");
      const raw = this.getAttribute("options");
      if (raw) {
        let options = null;
        try { options = JSON.parse(raw); } catch (err) { /* not JSON */ }
        if (!Array.isArray(options)) options = raw.split("\n");
        for (const option of options) {
          // Each option is either a string (value = label = text) or a
          // [value, label] pair (a select whose option labels differ
          // from the submitted values).
          const value = Array.isArray(option) ? String(option[0]).trim() : String(option).trim();
          const label = Array.isArray(option) && option[1] !== undefined
            ? String(option[1]).trim() : value;
          if (!value && !label) continue;
          const opt = doc.createElement("option");
          opt.value = value;
          opt.textContent = label;
          control.appendChild(opt);
        }
      }
    } else {
      control = doc.createElement("input");
      control.setAttribute("type", kind === "number" ? "number" : "text");
    }
    return control;
  }

  // -- value / control access ----------------------------------------------

  // The inner control element (forms attach their own listeners here).
  get control() { return this._control; }

  get value() {
    if (!this._control) return "";
    if (this._kind === "checkbox") return this._toBool(this._control.checked);
    return this._control.value;
  }

  set value(value) {
    // A programmatic write is not a user interaction: it resets the
    // field to pristine (the user has not touched it) before writing
    // the value, so a form loading saved values never marks the field.
    this._touched = false;
    this._writeControl(value);
    this._evaluate();
  }

  // Writes the value onto the inner control without evaluating the
  // marker (used for the initial value, before any baseline exists).
  _writeControl(value) {
    if (!this._control) return;
    if (this._kind === "checkbox") {
      this._control.checked = this._toBool(value);
    } else {
      this._control.value = value === null || value === undefined
        ? "" : String(value);
    }
  }

  // -- baseline + modified tracking -----------------------------------------

  // Normalizes the stored baseline and the current value into the
  // comparable shapes: trimmed string for text-ish kinds, numeric
  // (empty means 0) for numbers, boolean for checkboxes.
  _normalize(value) {
    if (this._kind === "checkbox") return this._toBool(value);
    const text = String(value === null || value === undefined
      ? "" : value).trim();
    if (this._kind === "number") {
      if (text === "") return 0;
      const num = Number(text);
      return Number.isFinite(num) ? num : text;
    }
    return text;
  }

  // Explicit boolean coercion for attribute- and property-derived
  // values. Bare Boolean() is not portable across engines for strings:
  // some treat every non-empty string (including "0" and "false") as
  // truthy. The falsy spellings a form may write are recognized here,
  // so checkbox semantics never depend on the engine's truthiness.
  _toBool(value) {
    if (typeof value === "string") {
      const text = value.trim().toLowerCase();
      if (text === "" || text === "0" || text === "false"
          || text === "off" || text === "no" || text === "none") {
        return false;
      }
      return true;
    }
    return Boolean(value);
  }

  // True when the current value drifts from the baseline. This is the
  // pure value diff, independent of interaction; without a baseline
  // nothing drifts. The marker itself (_evaluate) additionally gates on
  // _touched, so this diff alone never marks the field.
  _isModified() {
    if (!this._hasBaseline) return false;
    return this._normalize(this.value) !== this._baselineRaw;
  }

  // Re-evaluates the marker. modified means touched-and-different from
  // the baseline: an untouched field never shows the marker, no matter
  // how far its value drifts. _isModified() stays the pure diff; the
  // gating on _touched lives here, keeping the two concepts separate.
  _evaluate() {
    const modified = this._touched && this._isModified();
    if (modified === this._modified) return;
    this._modified = modified;
    this.classList.toggle("modified", modified);
  }

  // True when the field currently shows the modified marker.
  get modified() { return this._modified; }

  // -- error state ---------------------------------------------------------

  // The displayed error message, "" when the field is not invalid.
  get error() { return this._error; }

  // Enters the error state: the host `invalid` class (the sheet paints
  // the control's danger outline) and the message in the hint slot in
  // place of the field's own hint. The next user input on the control
  // clears it; clearError() is the explicit seam for a form that clears
  // on its own terms. A falsy message is not an error state.
  setError(message) {
    const text = message === null || message === undefined
      ? "" : String(message);
    if (!text) return;
    this._error = text;
    this.classList.add("invalid");
    this._renderHint();
  }

  // Leaves the error state, restoring the field's own hint text.
  clearError() { this._clearErrorState(); }

  // Shared by the public seam and the control's input/change listeners:
  // no-op while the field is already clean, so a stray clear cannot
  // disturb a hint the error state never touched.
  _clearErrorState() {
    if (!this._error) return;
    this._error = "";
    this.classList.remove("invalid");
    this._renderHint();
  }

  // Renders the hint slot: the error message while invalid, the
  // field's own hint otherwise. The slot is hidden only when there is
  // nothing to show (no hint and no error), matching configure()'s
  // hidden-when-empty presentation.
  _renderHint() {
    const text = this._error || this._hintText;
    this._hint.textContent = text;
    this._hint.hidden = !text;
  }

  // Stores a new baseline (same shape as the value setter accepts) and
  // resets the field to pristine before re-evaluating. Re-arming a
  // baseline — a form saving, loading a record, or a blank-then-load
  // field taking its baseline after the value arrives — means "the
  // user has not touched anything and everything matches again", so
  // _touched clears: the field ends unmarked without a flash of marks,
  // because the baseline and the current value are compared in one
  // synchronous step.
  setBaseline(value) {
    this._touched = false;
    this._baselineRaw = this._normalize(value);
    this._hasBaseline = true;
    this._evaluate();
  }
}

if (typeof customElements !== "undefined"
    && typeof customElements.define === "function") {
  customElements.define("stylized-field", StylizedFieldElement);
}