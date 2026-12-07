import assert from "node:assert/strict";
import { test } from "node:test";

// Node strips the types of this TypeScript module. It has no imports on purpose, so it runs here without the build.
import { apiErrorMessage, readErrorInfo } from "../src/utils/api/error-message.ts";

/** A small t() like the one of i18next: texts per key, {{name}} placeholders and defaultValue. */
function translator(texts) {
  return (key, options = {}) => {
    const text = texts[key] ?? options.defaultValue ?? key;
    return text.replace(/{{\s*(\w+)\s*}}/g, (_, name) => String(options[name] ?? ""));
  };
}

const t = translator({
  "errors.not_found": "Nicht gefunden.",
  "errors.instance_admin_required": "Administratorzugriff ist erforderlich.",
  "errors.rate_limited": "Zu viele Anfragen. Versuche es später erneut.",
  "errors.rate_limited_retry": "Zu viele Anfragen. Versuche es in {{retry_after}} Sekunden erneut.",
  "errors.validation_error": "Die Anfrage enthält ungültige Daten.",
  "errors.file_too_large": "Die Datei ist zu groß.",
  "errors.server_error": "Der Server konnte die Anfrage nicht verarbeiten.",
});

const body = (code, detail, extra = {}) => ({ code, detail, error: detail, ...extra });

test("readErrorInfo reads code, detail, parameters and fields", () => {
  const info = readErrorInfo(body("rate_limited", "Too many.", { params: { retry_after: 5 }, fields: { a: [{ code: "x", detail: "y" }] } }));
  assert.equal(info.code, "rate_limited");
  assert.equal(info.detail, "Too many.");
  assert.deepEqual(info.params, { retry_after: 5 });
  assert.deepEqual(info.fields, { a: [{ code: "x", detail: "y" }] });
});

test("readErrorInfo ignores payloads without a code and without a detail", () => {
  assert.equal(readErrorInfo(null), null);
  assert.equal(readErrorInfo("text"), null);
  assert.equal(readErrorInfo({ error: "Old style" }), null);
  assert.equal(readErrorInfo({ code: 5, detail: "x" }), null);
});

test("a known code is translated", () => {
  assert.equal(apiErrorMessage({ payload: body("not_found", "Not found.") }, t), "Nicht gefunden.");
  assert.equal(apiErrorMessage({ payload: body("instance_admin_required", "Administrator access is required.") }, t), "Administratorzugriff ist erforderlich.");
});

test("an unknown code shows the English detail", () => {
  assert.equal(apiErrorMessage({ payload: body("brand_new_code", "A new problem.") }, t), "A new problem.");
});

test("a rate limit with a wait time uses the text with the number", () => {
  const error = { payload: body("rate_limited", "Too many.", { params: { retry_after: 7 } }) };
  assert.equal(apiErrorMessage(error, t), "Zu viele Anfragen. Versuche es in 7 Sekunden erneut.");
  assert.equal(apiErrorMessage({ payload: body("rate_limited", "Too many.") }, t), "Zu viele Anfragen. Versuche es später erneut.");
});

test("a validation error shows the translated error of its first field when the code is known", () => {
  const error = { payload: body("validation_error", "Invalid.", { fields: { image: [{ code: "file_too_large", detail: "The file is too large." }] } }) };
  assert.equal(apiErrorMessage(error, t), "Die Datei ist zu groß.");
});

test("a validation error with an unknown field code shows the English text of the field", () => {
  const error = { payload: body("validation_error", "Invalid.", { fields: { name: [{ code: "required", detail: "This field is required." }] } }) };
  assert.equal(apiErrorMessage(error, t), "This field is required.");
});

test("a validation error without fields shows the translated general text", () => {
  assert.equal(apiErrorMessage({ payload: body("validation_error", "Invalid.") }, t), "Die Anfrage enthält ungültige Daten.");
});

test("an error without a code keeps its message", () => {
  assert.equal(apiErrorMessage(new Error("Network down"), t), "Network down");
  assert.equal(apiErrorMessage({ payload: { error: "Old style" }, message: "Old style" }, t), "Old style");
});

test("something unknown gets the general server error text", () => {
  assert.equal(apiErrorMessage(undefined, t), "Der Server konnte die Anfrage nicht verarbeiten.");
  assert.equal(apiErrorMessage("oops", t), "Der Server konnte die Anfrage nicht verarbeiten.");
});

test("a payload can be passed directly as well", () => {
  assert.equal(apiErrorMessage(body("not_found", "Not found."), t), "Nicht gefunden.");
});
