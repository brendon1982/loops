"use strict";

// Structural tests for the <stylized-field> custom element
// (static/js/stylized-field.js): the whole field package (label,
// control, hint, example) lives in the shadow DOM, and the
// baseline-tracked modified marker toggles per-kind without ever
// leaking "modified" text into the light DOM.

const { describe, it, expect, buildDom, run } = require("./harness.js");
const { loadClientModules } = require("./load.js");
const fs = require("fs");
const path = require("path");

const STATIC_DIR = path.join(__dirname, "..", "static");

let ctx, dom;

// Loads the client modules (registers <stylized-field>) and builds a
// document. The fake document must be installed BEFORE any field is
// created: the element resolves the document global when it builds
// its control.
function setup(bodyHtml) {
  ctx = loadClientModules();
  dom = buildDom("<!DOCTYPE html><html><body></body></html>");
  ctx.document = dom;
  dom.body.innerHTML = bodyHtml || "";
  return dom;
}

// Builds one <stylized-field> with the given attribute markup. The
// fake harness's upgrade constructs the element class as a fresh
// instance and copies the original node's own keys (including
// `attributes`) onto it AFTERWARD — so the constructor runs before
// any attributes are attached and attribute reads there always see
// none. The element therefore exposes configure() as a public seam
// that stays reconfigurable until it has actually seen a
// configuration attribute: build the instance, transplant the parsed
// attributes, then configure() — the same end state as a browser,
// where the attributes exist at upgrade time and the constructor
// reads them. A `value` in the markup is the initial value applied
// before any baseline is taken (the in-test equivalent of setting
// the control's value before the form arms its baseline).
function makeField(attrMarkup) {
  const attrs = {};
  const attrRe = /([a-zA-Z0-9-]+)(?:=\s*(?:"([^"]*)"|'([^']*)'))?/g;
  let m;
  while ((m = attrRe.exec(attrMarkup)) !== null) {
    const value = m[2] !== undefined ? m[2] : m[3];
    attrs[m[1]] = value === undefined ? "" : value;
  }
  const el = new ctx.StylizedFieldElement("stylized-field");
  el.tagName = "STYLIZED-FIELD";
  el._ownerDocument = dom;
  el.attributes = attrs;
  el.configure();
  dom.body.appendChild(el);
  return el;
}

// The shadow-root internals of a field.
function parts(el) {
  const root = el.shadowRoot;
  return {
    label: root.querySelector("label"),
    hint: root.querySelector(".hint"),
    example: root.querySelector(".hint-example"),
  };
}

// Simulates a real user interaction with the field's inner control:
// dispatches the input event on the control (the surface the component's
// own listener sits on). A programmatic `.value =` write is NOT an
// interaction and never marks the field; tests that expect a marker must
// call this after the write. This mirrors the established pattern in
// settings-markers.test.js.
function touch(el) {
  el.control.dispatchEvent({ type: "input" });
}

describe("<stylized-field>", () => {
  it("is registered as a custom element", () => {
    setup("");
    expect(ctx.customElements.get("stylized-field")).toBeTruthy();
  });

  describe("baseline tracking", () => {
    it("starts unmarked at the baseline", () => {
      // The field carries its current value alongside the baseline,
      // the way a form renders an entry: value written first, baseline
      // taken over it.
      const el = makeField('label="Model" value="gpt-4o" '
        + 'baseline="gpt-4o"');
      expect(el.classList.contains("modified")).toBeFalsy();
      expect(el.modified).toBeFalsy();
    });

    it("marks a text field whose value drifts after a user edit", () => {
      const el = makeField('label="Model" baseline="gpt-4o"');
      // A programmatic write alone does NOT mark: the user has not
      // touched the control, so the value drift is not a modification.
      el.value = "gpt-5";
      expect(el.modified).toBeFalsy();
      expect(el.classList.contains("modified")).toBeFalsy();
      // A real interaction (input on the control) marks the touched
      // field whose value differs from the baseline.
      touch(el);
      expect(el.modified).toBeTruthy();
      expect(el.classList.contains("modified")).toBeTruthy();
    });

    it("does not mark a whitespace-only drift on a text field", () => {
      // Text compares trimmed strings: padding around the baseline
      // value is not a change. Even after a user interaction, a
      // whitespace-only drift stays unmarked.
      const el = makeField('label="Model" baseline="gpt-4o"');
      el.value = "  gpt-4o  ";
      touch(el);
      expect(el.modified).toBeFalsy();
    });

    it("does not mark an untouched drift from load", () => {
      // The load case: a value differing from the baseline arrives with
      // no user interaction, so the field stays pristine (unmarked).
      const el = makeField('label="Model" baseline="gpt-4o"');
      el.value = "gpt-5";
      expect(el.modified).toBeFalsy();
      expect(el.classList.contains("modified")).toBeFalsy();
    });

    it("marks a numeric field whose value drifts after a user edit", () => {
      const el = makeField('kind="number" value="10" baseline="10"');
      el.value = "11";
      touch(el);
      expect(el.modified).toBeTruthy();
      // Numeric equality: "11" and "11.0" are the same number, and
      // re-arming the baseline over the drifted value clears the mark.
      el.value = "11.0";
      touch(el);
      expect(el.modified).toBeTruthy();
      el.setBaseline("11.0");
      expect(el.modified).toBeFalsy();
    });

    it("marks a checkbox whose checked state drifts after a user edit", () => {
      // Checkbox baselines compare with explicit boolean coercion
      // (the component does not rely on the engine's string
      // truthiness, which varies), so "false" is the falsy baseline
      // literal for an unchecked field.
      const el = makeField('kind="checkbox" baseline="false"');
      expect(el.modified).toBeFalsy();
      el.value = true;
      el.control.dispatchEvent({ type: "change" });
      expect(el.modified).toBeTruthy();
      el.value = false;
      el.control.dispatchEvent({ type: "change" });
      expect(el.modified).toBeFalsy();
    });

    it("compares a select's value like text", () => {
      const el = makeField(
        "kind=\"select\" options='[\"strip\", \"full\"]' value=\"strip\" "
        + "baseline=\"strip\"");
      expect(el.modified).toBeFalsy();
      el.value = "full";
      el.control.dispatchEvent({ type: "change" });
      expect(el.modified).toBeTruthy();
      el.value = "strip";
      el.control.dispatchEvent({ type: "change" });
      expect(el.modified).toBeFalsy();
    });

    it("setBaseline resets to pristine and re-arms tracking", () => {
      const el = makeField('baseline="a"');
      // A touched drift marks the field.
      el.value = "b";
      touch(el);
      expect(el.modified).toBeTruthy();
      // Re-arming the baseline over the drifted value resets to
      // pristine (touched clears): the field is unmarked again.
      el.setBaseline("b");
      expect(el.modified).toBeFalsy();
      // Re-armed: a further touched drift marks again.
      el.value = "c";
      touch(el);
      expect(el.modified).toBeTruthy();
    });

    it("setBaseline with the current value never flashes a mark", () => {
      // The async-load case: a field built blank, given a real value
      // before the baseline lands. The baseline arrives after the
      // value; the field must end (and stay) unmarked — no transient
      // modified state between the value write and setBaseline.
      const el = makeField("");
      el.value = "real";
      // Without a baseline nothing can be marked: a value write alone
      // must never mark the blank-field-then-load case.
      expect(el.modified).toBeFalsy();
      expect(el.classList.contains("modified")).toBeFalsy();
      el.setBaseline("real");
      expect(el.modified).toBeFalsy();
      // And equal-but-differently-formatted writes stay unmarked.
      el.value = "real ";
      expect(el.modified).toBeFalsy();
    });

    it("the baseline attribute sets the initial baseline", () => {
      const el = makeField('kind="number" value="5" baseline="5"');
      el.value = "5";
      expect(el.modified).toBeFalsy();
      el.value = "6";
      touch(el);
      expect(el.modified).toBeTruthy();
    });
  });

  describe("field package rendering", () => {
    it("renders label, hint, and example in the shadow DOM", () => {
      const el = makeField(
        'label="Base URL" hint="The API endpoint." '
        + 'example="https://api.example.com" baseline=""');
      const p = parts(el);
      expect(p.label.textContent).toBe("Base URL");
      expect(p.hint.textContent).toBe("The API endpoint.");
      expect(p.hint.hidden).toBeFalsy();
      expect(p.example.textContent).toBe("https://api.example.com");
      expect(p.example.hidden).toBeFalsy();
    });

    it("hides the example line when no example attribute is given", () => {
      const el = makeField('label="Model" hint="Pick one."');
      const p = parts(el);
      expect(p.example.hidden).toBeTruthy();
      expect(p.example.textContent).toBe("");
    });

    it("exposes the inner control for forms to read and write", () => {
      const el = makeField('kind="text" baseline="x"');
      const control = el.control;
      expect(control).toBeTruthy();
      // The control is inside the shadow root, not the light DOM
      // (as a child of the label row).
      expect(control.parentNode).toBeTruthy();
      expect(el.shadowRoot.contains(control)).toBeTruthy();
      el.value = "written";
      expect(control.value).toBe("written");
      control.value = "typed";
      expect(el.value).toBe("typed");
    });

    // The ::part(control) CSS rules (css/stylized-field.css) target the
    // part name, so the built control must carry part="control" — for
    // every kind the component builds.
    it("exposes part=\"control\" on every control kind", () => {
      const kinds = ["text", "number", "checkbox", "select", "textarea"];
      for (const kind of kinds) {
        const el = makeField(`kind="${kind}" options='["a", "b"]' baseline=""`);
        expect(el.control.getAttribute("part")).toBe("control");
      }
    });

    // The built control is a direct shadow child of the label row,
    // placed after the <label> for the stacked kinds (transparent row:
    // it flows beneath the label); the checkbox kind places it before
    // the label so the flex row shows the box first (its own test).
    it("places the control inside the label row, after the label", () => {
      const el = makeField('label="Base URL" hint="The API endpoint." '
        + 'example="https://api.example.com" baseline=""');
      const root = el.shadowRoot;
      const row = root.querySelector(".label-row");
      const control = el.control;
      const label = row.querySelector("label");
      expect(row).toBeTruthy();
      expect(el.shadowRoot.contains(control)).toBe(true);
      expect(control.getAttribute("part")).toBe("control");
      // Plain DOM placement (insertBefore), not a slot assignment: a
      // slotted child's position is engine-dependent, the control's
      // own box position is not.
      expect(control.getAttribute("slot")).toBe(null);
      // The row's element children are the label and the control —
      // the control directly after the label (the whitespace text
      // nodes between them come from the template's formatting and
      // the element-only `children` view skips them).
      const kids = [...row.children];
      expect(kids[0] === label).toBe(true);
      expect(kids[1] === control).toBe(true);
      // The root keeps the stacked flow order: style, row, hint,
      // example.
      expect([...root.children].indexOf(row)
        < [...root.children].indexOf(root.querySelector(".hint"))).toBe(true);
    });

    // Checkbox layout: the label row carries a `checkbox` class (and
    // only checkboxes do) so the shadow flex rule puts the control and
    // its label on one row, box first. The other kinds keep the
    // transparent row (`display: contents`).
    describe("checkbox row layout", () => {
      it("marks the label row with the checkbox class for checkbox fields", () => {
        const cb = makeField('kind="checkbox" label="Verbose" baseline="false"');
        const row = cb.shadowRoot.querySelector(".label-row");
        expect(row.hasClass("checkbox")).toBe(true);
      });

      it("leaves the label row unclassed for every other kind", () => {
        const kinds = ["text", "number", "select", "textarea"];
        for (const kind of kinds) {
          const el = makeField(`kind="${kind}" options='["a", "b"]' baseline=""`);
          const row = el.shadowRoot.querySelector(".label-row");
          expect(row.hasClass("checkbox")).toBe(false);
        }
      });

      it("lays the control and the label out on one row, box first", () => {
        // Box first, label after: the control is inserted directly
        // BEFORE the <label> in the row, and the checkbox flex rule
        // puts them on one line.
        const el = makeField('kind="checkbox" label="Verbose" baseline="false"');
        const row = el.shadowRoot.querySelector(".label-row");
        const kids = [...row.children];
        expect(kids[0] === el.control).toBe(true);
        // The label sits directly after the control (the row's
        // element children are exactly those two; the whitespace
        // text nodes between them are template formatting, which the
        // element-only `children` view skips).
        expect(kids.length).toBe(2);
        expect(kids[1].tagName === "LABEL").toBe(true);
        expect(el.shadowRoot.contains(el.control)).toBe(true);
      });

      it("keeps the hint below the label row", () => {
        // The one-row layout applies to box + label only; the hint
        // stays a separate shadow block under the row.
        const el = makeField('kind="checkbox" label="Verbose" '
          + 'hint="Print full output." baseline="false"');
        const root = el.shadowRoot;
        const row = root.querySelector(".label-row");
        const hint = root.querySelector(".hint");
        expect([...root.children].indexOf(row)
          < [...root.children].indexOf(hint)).toBe(true);
      });

      it("ships the flex row rule for the checkbox class", () => {
        const js = fs.readFileSync(
          path.join(STATIC_DIR, "js", "stylized-field.js"), "utf-8");
        expect(js).toContain(".label-row.checkbox {");
        expect(js).toContain("display: flex;");
        // The outer sheet's width rules would stretch the checkbox
        // across the row as a flex item; the shadow rule keeps it at
        // its native box size.
        expect(js).toContain('.label-row.checkbox input[type="checkbox"]');
      });
    });

    it("passes control attributes through to the inner control", () => {
      const el = makeField(
        'kind="number" min="1" max="10" step="2" autocomplete="off" '
        + 'baseline="4"');
      const control = el.control;
      expect(control.getAttribute("type")).toBe("number");
      expect(control.getAttribute("min")).toBe("1");
      expect(control.getAttribute("max")).toBe("10");
      expect(control.getAttribute("step")).toBe("2");
      expect(control.getAttribute("autocomplete")).toBe("off");
    });

    it("defers the build until a document exists, then configures fully", () => {
      // The harness's upgrade walk constructs the class before any
      // document is attached to the instance (buildDom upgrades with
      // no owner document yet). The constructor must not throw and
      // must not build against a missing document; the field stays
      // reconfigurable, and the documented post-upgrade call — owner
      // document set, attributes transplanted, configure() — produces
      // the same end state as a browser's populated construction.
      // No owner document and no global document reachable (buildDom's
      // upgrade walk constructs before ctx.document is assigned):
      // configure() must defer, not throw. Both the construction and
      // the deferred configure() call must see a null document, so the
      // global is nulled for the whole sequence.
      const savedDocument = ctx.document;
      ctx.document = null;
      try {
        const el = new ctx.StylizedFieldElement("stylized-field");
        el.tagName = "STYLIZED-FIELD";
        el.configure();
        expect(el.control).toBeFalsy();
        expect(el.shadowRoot.querySelector("label")).toBeTruthy();
        // The deferred build: attributes + owner document, then
        // configure() (the same seam makeField documents).
        el._ownerDocument = dom;
        el.attributes = { label: "Deferred", hint: "Built later."
          + "", kind: "number", min: "1" };
        el.configure();
        const p = parts(el);
        expect(p.label.textContent).toBe("Deferred");
        expect(p.hint.textContent).toBe("Built later.");
        expect(el.control).toBeTruthy();
        expect(el.control.getAttribute("type")).toBe("number");
        expect(el.control.getAttribute("min")).toBe("1");
      } finally {
        ctx.document = savedDocument;
      }
    });
  });

  describe("marker stays out of the light DOM", () => {
    it("never renders 'modified' text in the light DOM", () => {
      // A later goal asserts this; pin it here. The marker is CSS +
      // a host class — the words never appear as light-DOM content.
      const el = makeField('label="Model" hint="Pick one." '
        + 'baseline="gpt-4o"');
      el.value = "gpt-5";
      touch(el);
      expect(el.modified).toBeTruthy();
      // The light DOM holds no field content at all (everything lives
      // in the shadow root), so "modified" cannot leak from here.
      expect(el.textContent).not.toContain("modified");
      const lightHtml = fs.readFileSync(
        path.join(STATIC_DIR, "partials", "view-settings.html"), "utf-8");
      expect(lightHtml).not.toContain("modified");
    });
  });
});

describe("stylized-field.css wiring", () => {
  it("both page assemblies load the sheet after components.css", () => {
    const linkRe = /<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"[^>]*>/g;
    for (const partial of ["head.html", "control_head.html"]) {
      const html = fs.readFileSync(
        path.join(STATIC_DIR, "partials", partial), "utf-8");
      const hrefs = [];
      let m;
      while ((m = linkRe.exec(html)) !== null) hrefs.push(m[1]);
      const idx = hrefs.indexOf("css/stylized-field.css");
      // The sheet is present, and components.css sits right before it.
      expect(idx !== -1).toBeTruthy();
      expect(hrefs[idx - 1]).toBe("css/components.css");
    }
  });

  it("both script lists load stylized-field.js", () => {
    const scriptRe = /<script src="([^"]+)"><\/script>/g;
    for (const partial of ["foot.html", "control_foot.html"]) {
      const html = fs.readFileSync(
        path.join(STATIC_DIR, "partials", partial), "utf-8");
      const srcs = [];
      let m;
      while ((m = scriptRe.exec(html)) !== null) srcs.push(m[1]);
      expect(srcs).toContain("js/stylized-field.js");
    }
  });

  it("the marker rules mirror the in-place form effect with tokens", () => {
    const css = fs.readFileSync(
      path.join(STATIC_DIR, "css", "stylized-field.css"), "utf-8");
    expect(css).toContain("stylized-field.modified::part(control)");
    expect(css).toContain("outline: 1px solid var(--warn)");
    expect(css).toContain("outline-offset: 1px");
    expect(css).toContain('content: " \\2022 modified"');
    expect(css).toContain("stylized-field.modified::part(hint)::after");
  });
});

run();