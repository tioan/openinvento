import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("./check-texts.js", import.meta.url));

/** Runs the check on a temporary repository root that holds the given files (path to content). */
async function runCheck(files) {
  const root = await mkdtemp(path.join(os.tmpdir(), "text-check-"));
  try {
    for (const [name, content] of Object.entries(files)) {
      const target = path.join(root, name);
      await mkdir(path.dirname(target), { recursive: true });
      await writeFile(target, typeof content === "string" ? content : JSON.stringify(content));
    }
    const result = spawnSync(process.execPath, [script], {
      env: { ...process.env, TEXT_CHECK_ROOT: root },
      encoding: "utf8",
    });
    return { status: result.status, output: `${result.stdout}${result.stderr}` };
  } finally {
    await rm(root, { recursive: true, force: true });
  }
}

const component = (body) => `import { useTranslation } from "react-i18next"
export function Example() {
  const { t } = useTranslation()
  return (${body})
}
`;

test("hard-coded UI texts: flags a text node outside t()", async () => {
  const result = await runCheck({ "frontend/src/Example.tsx": component("<p>Save the article</p>") });
  assert.equal(result.status, 1);
  assert.match(result.output, /src\/Example\.tsx:\d+: hard-coded text "Save the article"/);
});

test("hard-coded UI texts: flags text-bearing attributes", async () => {
  const result = await runCheck({ "frontend/src/Example.tsx": component('<button aria-label="Close dialog" title={t("x")} />') });
  assert.equal(result.status, 1);
  assert.match(result.output, /hard-coded text "Close dialog"/);
});

test("hard-coded UI texts: flags strings inside conditional expressions", async () => {
  const result = await runCheck({ "frontend/src/Example.tsx": component('<span>{loading ? "Saving the data" : t("save")}</span>') });
  assert.equal(result.status, 1);
  assert.match(result.output, /hard-coded text "Saving the data"/);
});

test("hard-coded UI texts: flags messages of errors thrown for the user", async () => {
  const result = await runCheck({ "frontend/src/util.ts": 'export function f() { throw new Error("The item could not be found.") }\n' });
  assert.equal(result.status, 1);
  assert.match(result.output, /hard-coded text "The item could not be found\."/);
});

test("hard-coded UI texts: a single lower case word in a text attribute is a text", async () => {
  const result = await runCheck({ "frontend/src/Example.tsx": component('<nav aria-label="breadcrumb" className="w-4" />') });
  assert.equal(result.status, 1);
  assert.match(result.output, /hard-coded text "breadcrumb"/);
  assert.doesNotMatch(result.output, /w-4/);
});
test("hard-coded UI texts: flags the text properties of objects, as in a list of navigation links", async () => {
  const code = 'export const links = [{ title: "Help", url: "/help" }, { label: "Search", to: "/search" }]\n';
  const result = await runCheck({ "frontend/src/nav.ts": code });
  assert.equal(result.status, 1);
  assert.match(result.output, /hard-coded text "Help"/);
  assert.match(result.output, /hard-coded text "Search"/);
  assert.doesNotMatch(result.output, /\/help|\/search/);
});
test("hard-coded UI texts: object properties with a translation or a non-text name pass", async () => {
  const code = 'export const make = (t) => [{ title: t("nav.help"), url: "/help" }, { key: "help", icon: "life-buoy" }]\n';
  const result = await runCheck({ "frontend/src/nav.ts": code });
  assert.equal(result.status, 0, result.output);
});
test("hard-coded UI texts: a translation key in an object property is not a text", async () => {
  const code = 'export const fields = [{ key: "token", label: "settings.inventory.token" }]\n';
  const result = await runCheck({ "frontend/src/fields.ts": code });
  assert.equal(result.status, 0, result.output);
});
test("hard-coded UI texts: passes when every text goes through t()", async () => {
  const result = await runCheck({ "frontend/src/Example.tsx": component('<p title={t("a")}>{t("b")}</p>') });
  assert.equal(result.status, 0, result.output);
});

test("hard-coded UI texts: an allowlist entry for file and text lets the finding pass", async () => {
  const result = await runCheck({
    "frontend/src/Example.tsx": component("<p>Letter</p>"),
    "frontend/scripts/text-check-allowlist.json": { ui: [{ file: "src/Example.tsx", text: "Letter", reason: "paper size name" }] },
  });
  assert.equal(result.status, 0, result.output);
});

test("hard-coded UI texts: an allowlist entry that matches nothing is reported as a warning", async () => {
  const result = await runCheck({
    "frontend/src/Example.tsx": component("<p>{t('a')}</p>"),
    "frontend/scripts/text-check-allowlist.json": { ui: [{ file: "src/Example.tsx", text: "Gone", reason: "removed" }] },
  });
  assert.equal(result.status, 0, result.output);
  assert.match(result.output, /warning: allowlist entry .*"Gone".* is not used/);
});

test("brand name: OpenInvento is correct in prose", async () => {
  const result = await runCheck({ "README.md": "# OpenInvento\n\nOpenInvento is a self-hosted inventory manager.\n" });
  assert.equal(result.status, 0, result.output);
});

test("brand name: every other spelling in Markdown prose is flagged", async () => {
  for (const wrong of ["openinvento", "OPENINVENTO", "Openinvento", "openInvento", "OPENinvento", "Open Invento", "Open-Invento"]) {
    const result = await runCheck({ "README.md": `Welcome to ${wrong} today.\n` });
    assert.equal(result.status, 1, `${wrong}: ${result.output}`);
    assert.match(result.output, /README\.md:1: brand name "/, wrong);
  }
});

test("brand name: bold or emphasised wrong spellings are flagged", async () => {
  const result = await runCheck({ "SECURITY.md": "We take the security of **openinvento** seriously.\n" });
  assert.equal(result.status, 1);
  assert.match(result.output, /SECURITY\.md:1: brand name "openinvento"/);
});

test("brand name: URLs, paths, code, package names and environment variables are not prose", async () => {
  const markdown = [
    "See https://github.com/openinvento/openinvento for the source.",
    "Pull `ghcr.io/openinvento/openinvento:latest` and set `OPENINVENTO_MODULES`.",
    "[Docs](https://openinvento.github.io/docs) and the package openinvento-frontend.",
    "```sh",
    "docker run openinvento",
    "```",
    "The path is backend/openinvento/settings.py and the variable is OPENINVENTO_MODULES.",
    '<a href="https://openinvento.github.io/">OpenInvento</a>',
  ].join("\n");
  const result = await runCheck({ "README.md": markdown });
  assert.equal(result.status, 0, result.output);
});

test("brand name: a wrong spelling in a locale value is flagged, the correct one passes", async () => {
  const bad = await runCheck({ "frontend/src/locales/en.json": { title: "Welcome to openinvento" } });
  assert.equal(bad.status, 1);
  assert.match(bad.output, /locales\/en\.json: brand name "openinvento" in "title"/);
  const good = await runCheck({ "frontend/src/locales/en.json": { title: "Welcome to OpenInvento", name: "OpenInvento" } });
  assert.equal(good.status, 0, good.output);
});

test("brand name: a wrong spelling in JSX text or in a text string is flagged, an identifier string is not", async () => {
  const bad = await runCheck({ "frontend/src/Example.tsx": component("<h1>{t('a')} OPENINVENTO</h1>") });
  assert.equal(bad.status, 1);
  assert.match(bad.output, /brand name "OPENINVENTO"/);
  const code = 'export const a = "Welcome to Openinvento"\nexport const b = "openinvento"\nexport const c = "openinvento_modules"\n';
  const text = await runCheck({ "frontend/src/consts.ts": code });
  assert.equal(text.status, 1);
  assert.match(text.output, /consts\.ts:1: brand name "Openinvento"/);
  assert.doesNotMatch(text.output, /consts\.ts:2/);
  assert.doesNotMatch(text.output, /consts\.ts:3/);
});

test("brand name: plain text and YAML files of the project are checked line by line", async () => {
  const bad = await runCheck({ ".github/release-drafter.yml": "footer: |\n  **Thank you for using Openinvento!**\n" });
  assert.equal(bad.status, 1);
  assert.match(bad.output, /release-drafter\.yml:2: brand name "Openinvento"/);
});

test("the files of this repository pass both checks", () => {
  const result = spawnSync(process.execPath, [script], { encoding: "utf8" });
  assert.equal(result.status, 0, `${result.stdout}${result.stderr}`);
});
