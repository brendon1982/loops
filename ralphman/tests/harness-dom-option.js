"use strict";

// The <option> half of the fake DOM: the FakeOption subclass and the
// createElementWithOption factory hook, split out of harness-dom.js and
// attached here. Both halves form one class surface; the split is purely
// by area. Consumers keep requiring harness-dom.js, which pulls this in
// for its side effect. Mirrors the harness-events.js split pattern.

const { FakeElement } = require("./harness-dom.js");

// Minimal stand-in for the browser's HTMLOptionElement: writing the
// `value` property also reflects into the `value` attribute (a real
// <option> submits the value attribute when present, else its label as
// the text). Only the property write reflects; a direct write to the
// attributes map stays an attributes-only change, so this cannot mask a
// component that sets the attribute directly.
class FakeOption extends FakeElement {
  constructor() {
    super("option");
  }
  set value(value) {
    this.attributes.value = String(value);
    this._optionValue = String(value);
  }
  get value() {
    if (this._optionValue !== undefined) return this._optionValue;
    if (this.attributes.value !== undefined) return this.attributes.value;
    return this.textContent;
  }
}

// Routes createElement("option") to the option subclass. The document
// factory in harness-doc.js calls this hook through the shared module
// cache.
function createElementWithOption(tag) {
  return String(tag).toLowerCase() === "option"
    ? new FakeOption()
    : new FakeElement(tag);
}

module.exports = { FakeOption, createElementWithOption };
