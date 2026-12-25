"use strict";

// Tests for the <stylized-field> error state: setError(message) carries
// the host's `invalid` class and shows the message in the hint slot in
// place of the field's own prose hint; the next user input on the
// control (or an explicit clearError()) restores the hint verbatim. The
// error outranks the modified marker in the presentation — the sheet's
// invalid rules are asserted in stylized-field-css.test.js, the host
// class combination here. Structure and baseline tracking live in
// stylized-field.test.js.

const { describe, it, expect, run } = require("./harness.js");
const { setup, makeField, parts, touch, state } = require(
  "./stylized-field-test-helpers.js");

describe("<stylized-field> error state", () => {
  it("shows the message in the hint slot when setError is called", () => {
    setup("");
    const el = makeField('label="Base URL" hint="The API endpoint."');
    expect(el.error).toBe("");
    expect(el.classList.contains("invalid")).toBeFalsy();
    el.setError("Must start with https://");
    expect(el.error).toBe("Must start with https://");
    expect(el.classList.contains("invalid")).toBeTruthy();
    // The hint slot is the single rendering: the message replaces the
    // prose hint rather than sitting beside it.
    const p = parts(el);
    expect(p.hint.textContent).toBe("Must start with https://");
    expect(p.hint.hidden).toBeFalsy();
  });

  it("shows the message for a field with no hint of its own", () => {
    setup("");
    const el = makeField('label="Model"');
    expect(parts(el).hint.hidden).toBeTruthy();
    el.setError("Required");
    expect(parts(el).hint.textContent).toBe("Required");
    expect(parts(el).hint.hidden).toBeFalsy();
  });

  it("clearError restores the hint text and the normal presentation", () => {
    setup("");
    const el = makeField('label="Base URL" hint="The API endpoint."');
    el.setError("Must start with https://");
    el.clearError();
    expect(el.error).toBe("");
    expect(el.classList.contains("invalid")).toBeFalsy();
    expect(parts(el).hint.textContent).toBe("The API endpoint.");
    expect(parts(el).hint.hidden).toBeFalsy();
  });

  it("clearError hides the hint slot again for a hint-less field", () => {
    setup("");
    const el = makeField('label="Model"');
    el.setError("Required");
    el.clearError();
    expect(parts(el).hint.textContent).toBe("");
    expect(parts(el).hint.hidden).toBeTruthy();
  });

  it("restores the hint text exactly as it was configured", () => {
    // The restore is verbatim: the field's own hint survives an error
    // round trip with its spacing intact, because the component caches
    // it rather than re-deriving it from the slot.
    setup("");
    const el = makeField('hint="  Trailing spaces matter.  "');
    expect(parts(el).hint.textContent).toBe("  Trailing spaces matter.  ");
    el.setError("Too long");
    el.clearError();
    expect(parts(el).hint.textContent).toBe("  Trailing spaces matter.  ");
  });

  it("clears the error on user input on the control", () => {
    setup("");
    const el = makeField('label="Base URL" hint="The API endpoint."');
    el.setError("Must start with https://");
    expect(el.classList.contains("invalid")).toBeTruthy();
    touch(el);
    expect(el.error).toBe("");
    expect(el.classList.contains("invalid")).toBeFalsy();
    expect(parts(el).hint.textContent).toBe("The API endpoint.");
  });

  it("clears the error on change (select/checkbox commit)", () => {
    setup("");
    const el = makeField('kind="select" options=["a", "b"] hint="Pick one."');
    el.setError("Pick a value");
    el.control.dispatchEvent({ type: "change" });
    expect(el.classList.contains("invalid")).toBeFalsy();
    expect(parts(el).hint.textContent).toBe("Pick one.");
  });

  it("does not clear the error on a programmatic value write", () => {
    // Only a real interaction clears: a form re-writing the value (a
    // save, a load) leaves the message the form is showing alone.
    setup("");
    const el = makeField('label="Base URL" hint="The API endpoint."');
    el.setError("Must start with https://");
    el.value = "https://api.example.com";
    expect(el.classList.contains("invalid")).toBeTruthy();
    expect(parts(el).hint.textContent).toBe("Must start with https://");
  });

  it("re-enters the error state after it has been cleared", () => {
    setup("");
    const el = makeField('label="Base URL" hint="The API endpoint."');
    el.setError("Must start with https://");
    el.clearError();
    el.setError("Still not a URL");
    expect(el.error).toBe("Still not a URL");
    expect(parts(el).hint.textContent).toBe("Still not a URL");
    el.clearError();
    expect(parts(el).hint.textContent).toBe("The API endpoint.");
  });

  it("clears safely on a field that never built", () => {
    // The harness's deferred-build seam: a field configured with no
    // document yet has no control and no hint slot content, and a clear
    // before that build must not throw or leave stray state.
    setup("");
    const el = new state.ctx.StylizedFieldElement("stylized-field");
    el.tagName = "STYLIZED-FIELD";
    el.configure();
    expect(el.control).toBeFalsy();
    el.setError("Required");
    el.clearError();
    expect(el.error).toBe("");
    expect(el.classList.contains("invalid")).toBeFalsy();
  });

  it("ignores an empty message", () => {
    // An empty message is not an error state: the hint keeps its own
    // text and the host stays clean.
    setup("");
    const el = makeField('label="Model" hint="Pick one."');
    el.setError("");
    expect(el.error).toBe("");
    expect(el.classList.contains("invalid")).toBeFalsy();
    expect(parts(el).hint.textContent).toBe("Pick one.");
  });

  it("keeps the error out of the light DOM", () => {
    setup("");
    const el = makeField('label="Base URL" hint="The API endpoint."');
    el.setError("Must start with https://");
    // Everything the field renders lives in the shadow root, so the
    // message cannot leak into the light DOM the way the marker's
    // "modified" text must not.
    expect(el.textContent).not.toContain("https://");
  });

  it("leaves the marker tracking alone when it errors and clears", () => {
    // The error state is presentation on top of the baseline tracking:
    // a touched drift stays a drift across an error round trip.
    setup("");
    const el = makeField('label="Model" baseline="gpt-4o"');
    el.value = "gpt-5";
    touch(el);
    expect(el.modified).toBeTruthy();
    el.setError("Not a known model");
    expect(el.modified).toBeTruthy();
    expect(el.classList.contains("modified")).toBeTruthy();
    el.clearError();
    expect(el.modified).toBeTruthy();
  });

  it("reports invalid and modified together on a touched drift", () => {
    // Invalid beats modified in the presentation (the sheet's rules,
    // asserted in stylized-field-css.test.js); the state the component
    // hands the sheet is the class combination: both flags stay set.
    setup("");
    const el = makeField('label="Model" hint="Pick one." baseline="gpt-4o"');
    el.value = "gpt-5";
    touch(el);
    expect(el.classList.contains("modified")).toBeTruthy();
    el.setError("Not a known model");
    expect(el.classList.contains("invalid")).toBeTruthy();
    expect(el.classList.contains("modified")).toBeTruthy();
    // The error message still owns the hint slot while both are set.
    expect(parts(el).hint.textContent).toBe("Not a known model");
    // Clearing the error leaves the marker exactly as it was.
    el.clearError();
    expect(el.classList.contains("invalid")).toBeFalsy();
    expect(el.classList.contains("modified")).toBeTruthy();
    expect(parts(el).hint.textContent).toBe("Pick one.");
  });
});

run();
