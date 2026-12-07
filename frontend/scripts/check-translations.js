import { existsSync } from "node:fs";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

// I18N_LOCALES_DIRECTORY lets the tests of this script use their own locale files.
const localesDirectory = process.env.I18N_LOCALES_DIRECTORY
  ? path.resolve(process.env.I18N_LOCALES_DIRECTORY)
  : fileURLToPath(new URL("../src/locales/", import.meta.url));
const files = (await readdir(localesDirectory))
  .filter((file) => file.endsWith(".json"))
  .sort();

if (files.length === 0) {
  console.error(`No translation JSON files found in ${localesDirectory}`);
  process.exit(1);
}

const translations = new Map();
let hasErrors = false;

for (const file of files) {
  const filePath = path.join(localesDirectory, file);

  try {
    translations.set(path.basename(file, ".json"), JSON.parse(await readFile(filePath, "utf8")));
  } catch (error) {
    console.error(`${file}: invalid JSON (${error.message})`);
    hasErrors = true;
  }
}

if (hasErrors) process.exit(1);

const reference = translations.get("en");
if (!reference || !isObject(reference)) {
  console.error("en.json must exist and contain a JSON object to use as the reference locale.");
  process.exit(1);
}

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function flatten(value, prefix = "", result = new Map()) {
  for (const [key, child] of Object.entries(value)) {
    const fullKey = prefix ? `${prefix}.${key}` : key;
    if (isObject(child)) {
      flatten(child, fullKey, result);
    } else if (typeof child === "string") {
      result.set(fullKey, child);
    } else {
      console.error(`${fullKey}: translation values must be strings or nested objects.`);
      hasErrors = true;
    }
  }
  return result;
}

function interpolationVariables(value) {
  return [...value.matchAll(/{{\s*-?\s*([^{}]+?)\s*}}/g)]
    .map((match) => match[1].trim())
    .sort();
}

const referenceKeys = flatten(reference);

for (const [locale, translation] of translations) {
  if (locale === "en") continue;
  const localeKeys = flatten(translation);
  const extra = [...localeKeys.keys()].filter((key) => !referenceKeys.has(key));

  for (const key of extra) {
    console.error(`${locale}.json: key "${key}" does not exist in en.json`);
    hasErrors = true;
  }
  const missing = [...referenceKeys.keys()].filter((key) => !localeKeys.has(key));
  for (const key of missing) {
    console.error(`${locale}.json: key "${key}" is missing (defined in en.json)`);
    hasErrors = true;
  }
  for (const [key, value] of localeKeys) {
    if (!referenceKeys.has(key)) continue;
    const expected = interpolationVariables(referenceKeys.get(key));
    const actual = interpolationVariables(value);
    if (expected.join("\0") !== actual.join("\0")) {
      console.error(`${locale}.json: interpolation variables for "${key}" differ from en.json (expected: ${expected.join(", ") || "none"}; found: ${actual.join(", ") || "none"})`);
      hasErrors = true;
    }
  }
}

// Every error code of the backend (backend/openinvento/api_errors.py) needs a translation under errors.<code>
// in every locale file. I18N_ERROR_CODES_FILE overrides the file; an empty value switches the check off.
// Without the variable, the check is skipped when the backend file does not exist.
const defaultErrorCodesFile = fileURLToPath(new URL("../../backend/openinvento/api_errors.py", import.meta.url));
const explicitErrorCodesFile = process.env.I18N_ERROR_CODES_FILE;
const errorCodesFile = explicitErrorCodesFile === undefined ? defaultErrorCodesFile : explicitErrorCodesFile;
if (errorCodesFile !== "") {
  if (!existsSync(errorCodesFile)) {
    if (explicitErrorCodesFile !== undefined) {
      console.error(`error code list not found: ${errorCodesFile}`);
      hasErrors = true;
    }
  } else {
    const source = await readFile(errorCodesFile, "utf8");
    const codes = [...source.matchAll(/^\s*\("([a-z][a-z0-9_]*)",\s*\d{3},/gm)].map((match) => match[1]);
    if (codes.length === 0) {
      console.error(`no error codes found in ${errorCodesFile}`);
      hasErrors = true;
    }
    for (const [locale, translation] of translations) {
      const keys = flatten(translation);
      for (const code of codes) {
        if (!keys.has(`errors.${code}`)) {
          console.error(`${locale}.json: key "errors.${code}" is missing (error code of the backend list)`);
          hasErrors = true;
        }
      }
    }
  }
}
if (hasErrors) process.exit(1);
console.log(`Validated ${files.length} locale JSON files and their keys/interpolation variables against en.json.`);
