"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const settingsPath = path.join(
  __dirname, "..", "..", "src", "acoustic_sync", "web", "static", "settings.js"
);

assert.ok(fs.existsSync(settingsPath), "settings.js should exist at " + settingsPath);
require(settingsPath);

const Settings = globalThis.AcousticSyncSettings;
const KEY = "acoustic-sync.settings";

function makeControl(tagName, name, value, options = {}) {
  const tag = String(tagName).toUpperCase();
  const attributes = {};
  if (options.type) attributes.type = options.type;
  if (options.min !== undefined) attributes.min = String(options.min);
  if (options.max !== undefined) attributes.max = String(options.max);
  if (options.step !== undefined) attributes.step = String(options.step);
  if (options.required) attributes.required = "";
  if (options.ariaLabel) attributes["aria-label"] = options.ariaLabel;
  const control = {
    tagName: tag,
    name: name,
    value: value,
    disabled: Boolean(options.disabled),
    required: Boolean(options.required),
    min: options.min === undefined ? "" : String(options.min),
    max: options.max === undefined ? "" : String(options.max),
    type: options.type || (tag === "INPUT" ? "text" : undefined),
    labels: options.label ? [{ textContent: options.label }] : [],
    getAttribute(attribute) {
      const key = String(attribute).toLowerCase();
      return Object.prototype.hasOwnProperty.call(attributes, key) ? attributes[key] : null;
    }
  };
  if (options.validationMessage !== undefined) control.validationMessage = options.validationMessage;
  return control;
}

const FIELD_SPECS = [
  { tagName: "INPUT", name: "input_dir", value: "/media/footage", required: true, label: "Source folder" },
  { tagName: "INPUT", name: "output_xml", value: "/media/export/timeline.xml", required: true, label: "Output XML path" },
  { tagName: "INPUT", name: "fps", value: "25", required: true, label: "Exact frame rate" },
  { tagName: "INPUT", name: "confidence_threshold", value: "70", type: "number", min: 0, max: 100, step: 1, required: true, label: "Confidence" },
  { tagName: "INPUT", name: "workers", value: "8", type: "number", min: 1, max: 64, step: 1, required: true, label: "Workers" },
  { tagName: "INPUT", name: "min_support", value: "8", type: "number", min: 4, max: 100000, step: 1, required: true, label: "Min support" }
];

function makeForm(overrides = {}) {
  return {
    elements: FIELD_SPECS.map(spec => {
      const value = Object.prototype.hasOwnProperty.call(overrides, spec.name) ? overrides[spec.name] : spec.value;
      return makeControl(spec.tagName, spec.name, value, spec);
    })
  };
}

function makeStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem(key) {
      return data.has(key) ? data.get(key) : null;
    },
    setItem(key, value) {
      data.set(key, String(value));
    },
    removeItem(key) {
      data.delete(key);
    }
  };
}

function valuesOf(form) {
  const values = {};
  for (const element of form.elements) {
    if (element.name) values[element.name] = element.value;
  }
  return values;
}

test("module exports the settings API without a DOM", () => {
  assert.equal(typeof Settings, "object");
  assert.equal(Settings, globalThis.AcousticSyncSettings);
  assert.equal(Settings.STORAGE_KEY, KEY);
  assert.equal(Settings.VERSION, 1);
  assert.deepEqual(Settings.NUMERIC_FIELDS, ["confidence_threshold", "workers", "min_support"]);
  for (const name of [
    "fieldsFromForm", "convertNumericFields", "readSettings",
    "restoreSettings", "saveSettings", "validateForm"
  ]) {
    assert.equal(typeof Settings[name], "function", name + " should be a function");
  }
  assert.equal(typeof globalThis.document, "undefined");
  assert.equal(typeof globalThis.window, "undefined");
});

test("fieldsFromForm collects named controls and ignores unnamed, disabled and buttons", () => {
  const elements = [
    makeControl("INPUT", "input_dir", "/a"),
    makeControl("SELECT", "fps", "25"),
    makeControl("TEXTAREA", "notes", "line one"),
    makeControl("INPUT", "", "unnamed"),
    makeControl("INPUT", "disabled_input", "x", { disabled: true }),
    makeControl("SELECT", "disabled_select", "25", { disabled: true }),
    makeControl("TEXTAREA", "disabled_notes", "x", { disabled: true }),
    makeControl("BUTTON", "start", "Start"),
    makeControl("INPUT", "send", "Send", { type: "submit" }),
    makeControl("INPUT", "cancel", "Cancel", { type: "button" }),
    makeControl("INPUT", "clear", "Clear", { type: "reset" }),
    makeControl("INPUT", "image", "Image", { type: "image" }),
    makeControl("DIV", "container", "ignored")
  ];
  assert.deepEqual(Settings.fieldsFromForm({ elements }), {
    input_dir: "/a",
    fps: "25",
    notes: "line one"
  });
  const arrayLike = { elements: { 0: elements[0], 1: elements[1], length: 2 } };
  assert.deepEqual(Settings.fieldsFromForm(arrayLike), { input_dir: "/a", fps: "25" });
  assert.deepEqual(Settings.fieldsFromForm({}), {});
});

test("convertNumericFields converts only present numeric fields without defaults", () => {
  const input = {
    confidence_threshold: "70",
    workers: "8",
    min_support: "9",
    fps: "25",
    input_dir: "/a"
  };
  const converted = Settings.convertNumericFields(input);
  assert.deepEqual(converted, {
    confidence_threshold: 70,
    workers: 8,
    min_support: 9,
    fps: "25",
    input_dir: "/a"
  });
  assert.deepEqual(input, {
    confidence_threshold: "70",
    workers: "8",
    min_support: "9",
    fps: "25",
    input_dir: "/a"
  });
  const partial = Settings.convertNumericFields({ input_dir: "/a" });
  assert.deepEqual(partial, { input_dir: "/a" });
  assert.equal(Object.prototype.hasOwnProperty.call(partial, "min_support"), false);
  assert.deepEqual(Settings.convertNumericFields({ min_support: 9 }), { min_support: 9 });
});

test("readSettings accepts only version 1 objects with plain fields", () => {
  const valid = { version: 1, fields: { min_support: "9", input_dir: "/a" }, preset: "25" };
  assert.deepEqual(Settings.readSettings(makeStorage({ [KEY]: JSON.stringify(valid) })), valid);
  assert.equal(Settings.readSettings(null), null);
  assert.equal(Settings.readSettings(undefined), null);
  assert.equal(Settings.readSettings({}), null);
  assert.equal(Settings.readSettings({ getItem: null }), null);
  assert.equal(Settings.readSettings({ getItem() { throw new Error("denied"); } }), null);
  assert.equal(Settings.readSettings(makeStorage()), null);
  assert.equal(Settings.readSettings(makeStorage({ [KEY]: "" })), null);
  assert.equal(Settings.readSettings(makeStorage({ [KEY]: "{broken" })), null);
  for (const raw of [
    "null", "[]", "\"text\"", "42",
    JSON.stringify({ version: 2, fields: {} }),
    JSON.stringify({ version: "1", fields: {} }),
    JSON.stringify({ fields: {} }),
    JSON.stringify({ version: 1 }),
    JSON.stringify({ version: 1, fields: null }),
    JSON.stringify({ version: 1, fields: [] }),
    JSON.stringify({ version: 1, fields: "text" })
  ]) {
    assert.equal(Settings.readSettings(makeStorage({ [KEY]: raw })), null, raw);
  }
});

test("restoreSettings applies string values and keeps missing fields untouched", () => {
  const form = makeForm();
  const saved = {
    version: 1,
    fields: {
      input_dir: "/saved/footage",
      confidence_threshold: "65",
      workers: 12,
      output_xml: null,
      min_support: "9"
    },
    preset: "30000/1001"
  };
  const storage = makeStorage({ [KEY]: JSON.stringify(saved) });
  const returned = Settings.restoreSettings(form, storage);
  assert.deepEqual(returned, saved);
  assert.equal(form.elements.find(element => element.name === "input_dir").value, "/saved/footage");
  assert.equal(form.elements.find(element => element.name === "confidence_threshold").value, "65");
  assert.equal(form.elements.find(element => element.name === "workers").value, "8");
  assert.equal(form.elements.find(element => element.name === "output_xml").value, "/media/export/timeline.xml");
  assert.equal(form.elements.find(element => element.name === "min_support").value, "9");
  assert.equal(form.elements.find(element => element.name === "fps").value, "25");
});

test("restoreSettings keeps the HTML default when old settings have no min_support", () => {
  const form = makeForm();
  const storage = makeStorage({
    [KEY]: JSON.stringify({ version: 1, fields: { input_dir: "/old", fps: "24" }, preset: "24" })
  });
  const returned = Settings.restoreSettings(form, storage);
  assert.equal(returned.version, 1);
  assert.equal(form.elements.find(element => element.name === "input_dir").value, "/old");
  assert.equal(form.elements.find(element => element.name === "fps").value, "24");
  assert.equal(form.elements.find(element => element.name === "min_support").value, "8");
  assert.equal(form.elements.find(element => element.name === "confidence_threshold").value, "70");
});

test("restoreSettings keeps invalid saved values visible and validateForm rejects them", () => {
  const form = makeForm();
  const storage = makeStorage({
    [KEY]: JSON.stringify({ version: 1, fields: { min_support: "3" } })
  });
  Settings.restoreSettings(form, storage);
  assert.equal(form.elements.find(element => element.name === "min_support").value, "3");
  assert.equal(
    Settings.validateForm(form),
    "Min support must be a whole number from 4 to 100000."
  );
});

test("restoreSettings survives broken data, wrong versions and unavailable storage", () => {
  const cases = [
    { storage: null },
    { storage: undefined },
    { storage: {} },
    { storage: { getItem() { throw new Error("denied"); } } },
    { storage: makeStorage() },
    { storage: makeStorage({ [KEY]: "{broken" }) },
    { storage: makeStorage({ [KEY]: JSON.stringify({ version: 2, fields: { min_support: "9" } }) }) },
    { storage: makeStorage({ [KEY]: JSON.stringify({ version: 1, fields: [] }) }) }
  ];
  for (const { storage } of cases) {
    const form = makeForm();
    const before = valuesOf(form);
    const returned = Settings.restoreSettings(form, storage);
    assert.equal(returned, null);
    assert.deepEqual(valuesOf(form), before);
  }
  const validForm = makeForm();
  const valid = { version: 1, fields: { input_dir: "/x" } };
  const returned = Settings.restoreSettings(validForm, makeStorage({ [KEY]: JSON.stringify(valid) }));
  assert.deepEqual(returned, valid);
});

test("restoreSettings does not throw for a throwing form and ignores non-control elements", () => {
  const storage = makeStorage({
    [KEY]: JSON.stringify({ version: 1, fields: { input_dir: "/a", action: "changed" } })
  });
  const throwingForm = {};
  Object.defineProperty(throwingForm, "elements", {
    get() { throw new Error("broken form"); }
  });
  assert.equal(Settings.restoreSettings(throwingForm, storage), null);
  const button = makeControl("BUTTON", "action", "Start");
  const div = makeControl("DIV", "input_dir", "unchanged");
  const form = { elements: [button, div] };
  Settings.restoreSettings(form, storage);
  assert.equal(button.value, "Start");
  assert.equal(div.value, "unchanged");
});

test("saveSettings writes version 1 with fields and preset and suppresses errors", () => {
  const form = makeForm({ min_support: "9" });
  const storage = makeStorage();
  Settings.saveSettings(form, storage, "25");
  const saved = JSON.parse(storage.getItem(KEY));
  assert.equal(saved.version, 1);
  assert.equal(saved.preset, "25");
  assert.equal(saved.fields.min_support, "9");
  assert.equal(saved.fields.confidence_threshold, "70");
  assert.equal(saved.fields.workers, "8");
  assert.equal(saved.fields.input_dir, "/media/footage");
  assert.equal(saved.fields.output_xml, "/media/export/timeline.xml");

  const noPreset = makeStorage();
  Settings.saveSettings(form, noPreset);
  const parsed = JSON.parse(noPreset.getItem(KEY));
  assert.equal(parsed.version, 1);
  assert.equal(Object.prototype.hasOwnProperty.call(parsed, "preset"), false);
  assert.equal(parsed.preset, undefined);

  assert.doesNotThrow(() => Settings.saveSettings(form, null, "25"));
  assert.doesNotThrow(() => Settings.saveSettings(form, undefined));
  assert.doesNotThrow(() => Settings.saveSettings(form, {}));
  assert.doesNotThrow(() => Settings.saveSettings(form, {
    setItem() { throw new Error("denied"); }
  }, "25"));
  const throwingForm = {};
  Object.defineProperty(throwingForm, "elements", {
    get() { throw new Error("broken form"); }
  });
  assert.doesNotThrow(() => Settings.saveSettings(throwingForm, makeStorage(), "25"));
});

test("saveSettings round-trips through restoreSettings", () => {
  const source = makeForm({ min_support: "9", confidence_threshold: "55", workers: "4" });
  const storage = makeStorage();
  Settings.saveSettings(source, storage, "custom");
  const target = makeForm();
  const restored = Settings.restoreSettings(target, storage);
  assert.equal(restored.preset, "custom");
  assert.equal(target.elements.find(element => element.name === "min_support").value, "9");
  assert.equal(target.elements.find(element => element.name === "confidence_threshold").value, "55");
  assert.equal(target.elements.find(element => element.name === "workers").value, "4");
  assert.equal(Settings.validateForm(target), null);
});

test("validateForm accepts a valid form and the numeric boundaries", () => {
  assert.equal(Settings.validateForm(makeForm()), null);
  for (const value of ["4", "8", "100000"]) {
    assert.equal(Settings.validateForm(makeForm({ min_support: value })), null, value);
  }
  for (const value of ["0", "70", "100"]) {
    assert.equal(Settings.validateForm(makeForm({ confidence_threshold: value })), null, value);
  }
  for (const value of ["1", "8", "64"]) {
    assert.equal(Settings.validateForm(makeForm({ workers: value })), null, value);
  }
});

test("validateForm rejects invalid Min support values with the attribute range", () => {
  const expected = "Min support must be a whole number from 4 to 100000.";
  for (const value of ["3", "100001", "8.5", "4.5", "100000.5", "", "   ", "abc", "-1"]) {
    const form = makeForm({ min_support: value });
    assert.equal(Settings.validateForm(form), expected, String(value));
  }
});

test("validateForm rejects invalid Confidence and Workers values", () => {
  assert.equal(
    Settings.validateForm(makeForm({ confidence_threshold: "101" })),
    "Confidence must be a whole number from 0 to 100."
  );
  assert.equal(
    Settings.validateForm(makeForm({ confidence_threshold: "-1" })),
    "Confidence must be a whole number from 0 to 100."
  );
  assert.equal(
    Settings.validateForm(makeForm({ confidence_threshold: "70.5" })),
    "Confidence must be a whole number from 0 to 100."
  );
  assert.equal(
    Settings.validateForm(makeForm({ confidence_threshold: "abc" })),
    "Confidence must be a whole number from 0 to 100."
  );
  for (const value of ["0", "65", "abc"]) {
    assert.equal(
      Settings.validateForm(makeForm({ workers: value })),
      "Workers must be a whole number from 1 to 64.",
      value
    );
  }
});

test("validateForm reports empty required fields using their labels", () => {
  assert.equal(
    Settings.validateForm(makeForm({ input_dir: "" })),
    "Source folder is required."
  );
  assert.equal(
    Settings.validateForm(makeForm({ input_dir: "   " })),
    "Source folder is required."
  );
  assert.equal(
    Settings.validateForm(makeForm({ output_xml: "" })),
    "Output XML path is required."
  );
  assert.equal(
    Settings.validateForm(makeForm({ fps: "" })),
    "Exact frame rate is required."
  );
});

test("validateForm returns the first error in form order", () => {
  const form = makeForm({ input_dir: "", min_support: "3" });
  assert.equal(Settings.validateForm(form), "Source folder is required.");
  const reversed = makeForm({ input_dir: "/ok", min_support: "3" });
  assert.equal(
    Settings.validateForm(reversed),
    "Min support must be a whole number from 4 to 100000."
  );
});

test("validateForm uses aria-label then labels then name and ignores native validationMessage", () => {
  const aria = makeControl("INPUT", "min_support", "3", {
    type: "number", min: 4, max: 100000, required: true, ariaLabel: "Minimum support",
    validationMessage: "Native message"
  });
  const labelled = makeControl("INPUT", "min_support", "3", {
    type: "number", min: 4, max: 100000, required: true, label: "Min support",
    validationMessage: "Native message"
  });
  const named = makeControl("INPUT", "min_support", "3", {
    type: "number", min: 4, max: 100000, required: true
  });
  assert.equal(
    Settings.validateForm({ elements: [aria] }),
    "Minimum support must be a whole number from 4 to 100000."
  );
  assert.equal(
    Settings.validateForm({ elements: [labelled] }),
    "Min support must be a whole number from 4 to 100000."
  );
  assert.equal(
    Settings.validateForm({ elements: [named] }),
    "min_support must be a whole number from 4 to 100000."
  );
});

test("validateForm ignores unnamed, disabled and button controls", () => {
  const form = {
    elements: [
      makeControl("INPUT", "", "", { required: true }),
      makeControl("INPUT", "min_support", "3", {
        type: "number", min: 4, max: 100000, required: true, disabled: true
      }),
      makeControl("BUTTON", "start", "Start", { required: true }),
      makeControl("INPUT", "send", "", { type: "submit", required: true }),
      makeControl("INPUT", "input_dir", "/a", { required: true })
    ]
  };
  assert.equal(Settings.validateForm(form), null);
  assert.equal(Settings.validateForm(null), null);
});
