import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("./check-translations.js", import.meta.url));

// errorCodesFile: source of a fake backend file with the list of error codes. Without it, the check of the error
// codes is switched off (an empty path), so these tests do not depend on the backend of this repository.
async function runCheck(locales, errorCodesFile) {
  const directory = await mkdtemp(path.join(os.tmpdir(), "i18n-check-"));
  try {
    for (const [name, content] of Object.entries(locales)) {
      await writeFile(path.join(directory, `${name}.json`), JSON.stringify(content));
    }
    let codesPath = "";
    if (errorCodesFile !== undefined) {
      codesPath = path.join(directory, "api_errors.py.txt");
      await writeFile(codesPath, errorCodesFile);
    }
    const result = spawnSync(process.execPath, [script], {
      env: { ...process.env, I18N_LOCALES_DIRECTORY: directory, I18N_ERROR_CODES_FILE: codesPath },
      encoding: "utf8",
    });
    return { status: result.status, output: `${result.stdout}${result.stderr}` };
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
}

test("passes when every locale has all keys of en.json", async () => {
  const result = await runCheck({
    en: { save: "Save", nested: { title: "Title" } },
    de: { save: "Speichern", nested: { title: "Titel" } },
  });
  assert.equal(result.status, 0, result.output);
});

test("reports a key that is missing in another locale", async () => {
  const result = await runCheck({
    en: { save: "Save", nested: { title: "Title" } },
    de: { save: "Speichern", nested: {} },
  });
  assert.equal(result.status, 1);
  assert.match(result.output, /de\.json: key "nested\.title" is missing/);
});

test("reports every missing key of every locale", async () => {
  const result = await runCheck({
    en: { save: "Save", saving: "Saving" },
    de: { save: "Speichern" },
    fr: {},
  });
  assert.equal(result.status, 1);
  assert.match(result.output, /de\.json: key "saving" is missing/);
  assert.match(result.output, /fr\.json: key "save" is missing/);
  assert.match(result.output, /fr\.json: key "saving" is missing/);
});

test("still reports a key that does not exist in en.json", async () => {
  const result = await runCheck({
    en: { save: "Save" },
    de: { save: "Speichern", extra: "Zusatz" },
  });
  assert.equal(result.status, 1);
  assert.match(result.output, /de\.json: key "extra" does not exist in en\.json/);
});

test("still reports different interpolation variables", async () => {
  const result = await runCheck({
    en: { hello: "Hello {{name}}" },
    de: { hello: "Hallo {{user}}" },
  });
  assert.equal(result.status, 1);
  assert.match(result.output, /interpolation variables for "hello" differ/);
});

test("the shipped locale files are complete", () => {
  const result = spawnSync(process.execPath, [script], { encoding: "utf8" });
  assert.equal(result.status, 0, `${result.stdout}${result.stderr}`);
});

const API_ERRORS_SOURCE = `API_ERRORS = _definitions(
    # Default codes of the HTTP statuses
    ("validation_error", 400, "The request contains invalid data."),
    ("not_found", 404, "Not found."),
    ("instance_admin_required", 403, "Administrator access is required."),
)
`;

test("error codes: passes when every locale translates every code of the backend list", async () => {
  const errors = { validation_error: "x", not_found: "y", instance_admin_required: "z" };
  const result = await runCheck({ en: { errors }, de: { errors } }, API_ERRORS_SOURCE);
  assert.equal(result.status, 0, result.output);
});

test("error codes: reports a code that has no translation in a locale", async () => {
  const result = await runCheck({
    en: { errors: { validation_error: "x", not_found: "y", instance_admin_required: "z" } },
    de: { errors: { validation_error: "x", not_found: "y" } },
  }, API_ERRORS_SOURCE);
  assert.equal(result.status, 1);
  assert.match(result.output, /de\.json: key "errors\.instance_admin_required" is missing \(error code of the backend list\)/);
});

test("error codes: en.json needs every code as well", async () => {
  const result = await runCheck({ en: { errors: { validation_error: "x" } } }, API_ERRORS_SOURCE);
  assert.equal(result.status, 1);
  assert.match(result.output, /en\.json: key "errors\.not_found" is missing \(error code of the backend list\)/);
  assert.match(result.output, /en\.json: key "errors\.instance_admin_required" is missing/);
});

test("error codes: a list without any code is an error, not a pass", async () => {
  const result = await runCheck({ en: { save: "Save" } }, "nothing here\n");
  assert.equal(result.status, 1);
  assert.match(result.output, /no error codes found/);
});

test("error codes: an explicit file that does not exist is an error", async () => {
  const directory = await mkdtemp(path.join(os.tmpdir(), "i18n-check-"));
  try {
    await writeFile(path.join(directory, "en.json"), JSON.stringify({ save: "Save" }));
    const result = spawnSync(process.execPath, [script], {
      env: { ...process.env, I18N_LOCALES_DIRECTORY: directory, I18N_ERROR_CODES_FILE: path.join(directory, "missing.py") },
      encoding: "utf8",
    });
    assert.equal(result.status, 1);
    assert.match(`${result.stdout}${result.stderr}`, /error code list not found/);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});
