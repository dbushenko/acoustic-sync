/*
 * Settings, validation and numeric-conversion helpers for the local web UI.
 * Classic script (no modules) that only works with the form and storage objects
 * passed by the caller, so it can be loaded in Node without a DOM.
 */
(function () {
  "use strict";

  const STORAGE_KEY = "acoustic-sync.settings";
  const VERSION = 1;
  const NUMERIC_FIELDS = ["confidence_threshold", "workers", "min_support"];
  const CONTROL_TAGS = ["INPUT", "SELECT", "TEXTAREA"];
  const NON_VALUE_INPUT_TYPES = ["button", "submit", "reset", "image"];

  function tagName(element) {
    return String((element && element.tagName) || "").toUpperCase();
  }

  function inputType(element) {
    if (tagName(element) !== "INPUT") return "";
    return String((element && element.type) || "text").toLowerCase();
  }

  function isControlTag(element) {
    return CONTROL_TAGS.indexOf(tagName(element)) !== -1;
  }

  function isButton(element) {
    return tagName(element) === "BUTTON" || NON_VALUE_INPUT_TYPES.indexOf(inputType(element)) !== -1;
  }

  function isControl(element) {
    return isControlTag(element) && !isButton(element);
  }

  function isDisabled(element) {
    return Boolean(element && element.disabled === true);
  }

  function attributeText(element, name) {
    if (!element) return "";
    if (typeof element.getAttribute === "function") {
      const value = element.getAttribute(name);
      if (value !== null && value !== undefined) return String(value);
    }
    const value = element[name];
    return value === null || value === undefined ? "" : String(value);
  }

  function hasAttribute(element, name) {
    if (!element) return false;
    if (typeof element.getAttribute === "function") {
      const value = element.getAttribute(name);
      if (value !== null && value !== undefined) return true;
    }
    const value = element[name];
    return value !== undefined && value !== null && value !== false;
  }

  function isRequired(element) {
    return hasAttribute(element, "required");
  }

  function fieldName(element) {
    const name = element && element.name;
    return typeof name === "string" && name !== "" ? name : "";
  }

  function fieldsFromForm(form) {
    const values = {};
    if (!form || !form.elements) return values;
    for (const element of Array.from(form.elements)) {
      if (!element || isDisabled(element) || !isControl(element)) continue;
      const name = fieldName(element);
      if (!name) continue;
      const type = inputType(element);
      if ((type === "checkbox" || type === "radio") && !element.checked) continue;
      const value = element.value;
      values[name] = value === null || value === undefined ? "" : String(value);
    }
    return values;
  }

  function convertNumericFields(values) {
    const converted = {};
    if (!values || typeof values !== "object") return converted;
    for (const key of Object.keys(values)) converted[key] = values[key];
    for (const field of NUMERIC_FIELDS) {
      if (Object.prototype.hasOwnProperty.call(converted, field)) {
        converted[field] = Number(converted[field]);
      }
    }
    return converted;
  }

  function readSettings(storage) {
    try {
      if (!storage || typeof storage.getItem !== "function") return null;
      const raw = storage.getItem(STORAGE_KEY);
      if (typeof raw !== "string" || raw === "") return null;
      const settings = JSON.parse(raw);
      if (!settings || typeof settings !== "object" || Array.isArray(settings)) return null;
      if (settings.version !== VERSION) return null;
      const fields = settings.fields;
      if (!fields || typeof fields !== "object" || Array.isArray(fields)) return null;
      return settings;
    } catch (_) {
      return null;
    }
  }

  function restoreSettings(form, storage) {
    const settings = readSettings(storage);
    if (!settings) return null;
    try {
      if (!form || !form.elements) return settings;
      for (const element of Array.from(form.elements)) {
        if (!element || !isControlTag(element)) continue;
        const name = fieldName(element);
        if (!name) continue;
        if (!Object.prototype.hasOwnProperty.call(settings.fields, name)) continue;
        const value = settings.fields[name];
        if (typeof value === "string") element.value = value;
      }
    } catch (_) {
      return null;
    }
    return settings;
  }

  function saveSettings(form, storage, preset) {
    try {
      if (!storage || typeof storage.setItem !== "function") return;
      const record = {
        version: VERSION,
        fields: fieldsFromForm(form),
        preset: typeof preset === "string" ? preset : undefined
      };
      storage.setItem(STORAGE_KEY, JSON.stringify(record));
    } catch (_) {
      /* Storage may be unavailable; the form stays usable. */
    }
  }

  function normalizeText(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/\s+/g, " ")
      .trim();
  }

  function labelFor(element) {
    const ariaLabel = normalizeText(attributeText(element, "aria-label"));
    if (ariaLabel) return ariaLabel;
    const labels = element && element.labels;
    if (labels && typeof labels.length === "number") {
      for (let index = 0; index < labels.length; index += 1) {
        const label = labels[index];
        const text = normalizeText(label && label.textContent);
        if (text) return text;
      }
    }
    return fieldName(element);
  }

  function validateForm(form) {
    if (!form || !form.elements) return null;
    for (const element of Array.from(form.elements)) {
      if (!element || isDisabled(element) || !isControl(element)) continue;
      const name = fieldName(element);
      if (!name) continue;
      const label = labelFor(element);
      const value = element.value === null || element.value === undefined ? "" : String(element.value);
      const numeric = NUMERIC_FIELDS.indexOf(name) !== -1 || inputType(element) === "number";
      if (numeric) {
        const min = attributeText(element, "min");
        const max = attributeText(element, "max");
        const trimmed = value.trim();
        const number = Number(trimmed);
        const outsideMin = min !== "" && number < Number(min);
        const outsideMax = max !== "" && number > Number(max);
        const invalid = trimmed === "" || !Number.isFinite(number) || !Number.isInteger(number) ||
          outsideMin || outsideMax;
        if (invalid) return label + " must be a whole number from " + min + " to " + max + ".";
      } else if (isRequired(element) && value.trim() === "") {
        return label + " is required.";
      }
    }
    return null;
  }

  globalThis.AcousticSyncSettings = {
    STORAGE_KEY: STORAGE_KEY,
    VERSION: VERSION,
    NUMERIC_FIELDS: NUMERIC_FIELDS,
    fieldsFromForm: fieldsFromForm,
    convertNumericFields: convertNumericFields,
    readSettings: readSettings,
    restoreSettings: restoreSettings,
    saveSettings: saveSettings,
    validateForm: validateForm
  };
})();
