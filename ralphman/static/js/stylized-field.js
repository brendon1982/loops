"use strict";

// <stylized-field> — one complete form field package: label, themed
// control, prose hint, and an optional example line, all inside the
// element's shadow DOM, plus a baseline-tracked "modified" marker.
//
// The marker is the standard form effect: when the current value
// drifts from the stored baseline, the control gains a warn-coloured
// outline and the hint gains a "• modified" suffix.
// The marker is pure CSS + a host class (see css/stylized-field.css) —
// the words "modified" never appear in the light DOM.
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
// configure() — the component's public seam, which stays
// reconfigurable until it has actually seen a configuration
// attribute. A field whose upgrade happens with no document available
// yet (the harness's buildDom walk) defers the same way: configure()
// builds nothing until an owner document exists.
//
// The inner control is exposed for forms to read/write and listen on:
//   value        getter/setter — checkbox reads/writes `checked`,
//                select reads/writes the option value, else `value`
//   control      the inner control element itself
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
</style>
<label part="label"></label>
<slot name="control"></slot>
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
    this._hint = root.querySelector(".hint");
    this._example = root.querySelector(".hint-example");

    // The baseline and the last evaluated state.
    this._baselineRaw = undefined;   // normalized baseline value
    this._hasBaseline = false;
    this._modified = false;
    // Pristine/touched tracking. A field starts pristine (the user has
    // not interacted with its control); only a real input/change event
    // on the inner control marks it touched. The modified marker means
    // "touched AND different from the baseline", never merely a value
    // drift: programmatic writes (a form loading saved values) and
    // setBaseline reset to pristine, so loading a record that differs
    // from its defaults does not flash marks.
    this._touched = false;

    // In a browser the configuration attributes are present at
    // construction, so configure() runs here and _built latches: the
    // field is built once. The fake test harness constructs the class
    // before any attributes are attached (its upgrade swaps node
    // identity afterwards), so the tests call configure() again once
    // the attributes are transplanted — the latch only sticks when a
    // call actually saw configuration, never for the attribute-blind
    // harness construct.
    this.configure();
  }

  // Reads the light-DOM configuration attributes and builds the field
  // package from them. Safe to call again after an attribute-blind
  // construction (the harness seam): the latch only sticks when a call
  // actually saw a configuration attribute, so a field built from
  // nothing reconfigures when its attributes arrive, and a real
  // browser's populated construction is never rebuilt.
  configure() {
    if (this._built) return;

    const kindAttr = this.getAttribute("kind") || "text";
    const kind = kindAttr === "number" || kindAttr === "checkbox" ||
      kindAttr === "select" || kindAttr === "textarea" ? kindAttr : "text";
    this._kind = kind;
    const passThrough = ["type", "min", "max", "step", "autocomplete",
      "rows", "placeholder"];
    const passthrough = {};
    for (const attr of passThrough) {
      const value = this.getAttribute(attr);
      if (value !== null) passthrough[attr] = value;
    }

    // Build the control for this kind against the element's owner
    // document (the fake test harness installs its document before
    // upgrading; a browser always has one). With neither available —
    // the harness's attribute-blind upgrade walk, where the class is
    // constructed before any document exists — defer the whole build:
    // _built stays unset and the documented post-attribute
    // configure() call does the real build once a document is set.
    const doc = this._ownerDocument || document;
    if (!doc || typeof doc.createElement !== "function") return;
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
    // control, so they are the only places that mark the field touched
    // (and re-evaluate the marker): input covers typing, change covers
    // select/checkbox/blur-commit.
    control.addEventListener("input", () => { this._touched = true; this._evaluate(); });
    control.addEventListener("change", () => { this._touched = true; this._evaluate(); });
    control.slot = "control";
    // Place the control where the template's <slot name="control"> sits —
    // between the label and the hint — so the shadow children order is
    // label -> control -> hint -> example (the visual order the sheet
    // assumes), not appended after the hint/example spans.
    this.shadowRoot.insertBefore(control, this._hint);
    this._control = control;

    // The initial value (from markup) lands before any baseline is
    // taken, so a field with both a value and a baseline starts
    // unmarked.
    const initialValue = this.getAttribute("value");
    if (initialValue !== null) this._writeControl(initialValue);

    // Label / hint / example from attributes.
    const labelText = this.getAttribute("label");
    if (labelText) this._label.textContent = labelText;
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

    // Latch only when configuration was actually seen: an
    // attribute-blind construction (the harness's) leaves the field
    // reconfigurable, so the explicit post-upgrade call does the real
    // build; a populated construction (a browser) is never rebuilt.
    this._built = this._sawConfigAttr();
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