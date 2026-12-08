// Checks two rules of the project (see CONTRIBUTING.md):
//
//   1. Every visible text of the frontend goes through i18next. Texts that are hard-coded on purpose are
//      listed with a reason in scripts/text-check-allowlist.json.
//   2. The product name is always spelled exactly "OpenInvento": never all lower case, all upper case, in
//      mixed forms or split ("Open Invento"). URLs, paths, code, package names and environment variables
//      are identifiers and not prose, so they keep their own spelling.
//
// TEXT_CHECK_ROOT overrides the repository root. The tests of this script use it for their own files.
import { existsSync } from "node:fs";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const root = process.env.TEXT_CHECK_ROOT
  ? path.resolve(process.env.TEXT_CHECK_ROOT)
  : fileURLToPath(new URL("../../", import.meta.url));
const frontend = path.join(root, "frontend");
const BRAND = "OpenInvento";
const BRAND_PATTERN = /open[ -]?invento/gi;
const IDENTIFIER_NEIGHBOUR = /[A-Za-z0-9_./:@\\-]/;
const SKIPPED_DIRECTORIES = new Set(["node_modules", "dist", ".git", ".worktrees"]);

const TEXT_ATTRIBUTES = new Set([
  "placeholder", "aria-label", "aria-description", "title", "alt", "label", "description", "content",
  "emptyText", "helperText", "tooltip", "heading", "caption", "summary", "aria-placeholder", "aria-roledescription",
]);
// Properties of objects that hold a visible text, for example { title: "Help", url: "/help" }.
const TEXT_PROPERTIES = new Set(["title", "label", "description", "placeholder", "tooltip", "heading", "caption", "emptyText", "helperText"]);
const MESSAGE_CALLS = new Set(["setError", "setMessage", "setStatus", "alert", "confirm", "toast", "Error", "setErrorMessage", "setFeedback"]);
const MESSAGE_PROPERTIES = new Set(["error", "success", "info", "warning", "message"]);

// Plain text files of the project in which the product name appears in prose.
const TEXT_FILES = [
  "README.md", "CONTRIBUTING.md", "SECURITY.md", "docs.md", "frontend/README.md", "backend/modules/README.md",
  ".github/release-drafter.yml", "frontend/index.html",
];
const TEXT_FILE_PATTERNS = [{ directory: "CLA", extension: ".md" }, { directory: ".github", extension: ".md", recursive: true }];

const problems = [];
const warnings = [];

function relativeTo(base, file) {
  return path.relative(base, file).split(path.sep).join("/");
}

async function walk(directory, predicate, recursive = true, found = []) {
  if (!existsSync(directory)) return found;
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      if (recursive && !SKIPPED_DIRECTORIES.has(entry.name)) await walk(full, predicate, recursive, found);
    } else if (predicate(full)) {
      found.push(full);
    }
  }
  return found;
}

// ---------------------------------------------------------------------------------------------------------
// Rule 2: the spelling of the product name

/** Returns the spellings of the product name in a text that are not exactly "OpenInvento". */
export function wrongBrandSpellings(text) {
  const found = [];
  for (const match of text.matchAll(BRAND_PATTERN)) {
    const spelling = match[0];
    if (spelling === BRAND) continue;
    const before = text[match.index - 1] ?? "";
    const after = text[match.index + spelling.length] ?? "";
    const split = /[ -]/.test(spelling);
    // A bare spelling inside an identifier, a path, a URL or a variable name is not prose.
    if (!split && (IDENTIFIER_NEIGHBOUR.test(before) || IDENTIFIER_NEIGHBOUR.test(after))) continue;
    if (split && (/[A-Za-z0-9]/.test(before) || /[A-Za-z0-9]/.test(after))) continue;
    found.push(spelling);
  }
  return found;
}

function blank(text) {
  return text.replace(/[^\n]/g, " ");
}

/** Removes everything that is not prose from Markdown, HTML and YAML text while keeping the line numbers. */
function maskNonProse(text, kind) {
  let masked = text;
  if (kind === "markdown") masked = masked.replace(/^(```|~~~)[^\n]*\n[\s\S]*?\n\1[^\n]*$/gm, blank);
  if (kind !== "yaml") masked = masked.replace(/`[^`\n]*`/g, blank);
  if (kind === "markdown") masked = masked.replace(/\]\([^)\n]*\)/g, blank).replace(/^\[[^\]\n]+\]:\s*\S+/gm, blank);
  masked = masked.replace(/<[^>\n]*>/g, blank).replace(/\b[a-z][a-z0-9+.-]*:\/\/[^\s)>"'`]+/gi, blank);
  return masked;
}

function checkProseText(file, text, kind) {
  const masked = maskNonProse(text, kind);
  masked.split("\n").forEach((line, index) => {
    for (const spelling of wrongBrandSpellings(line)) {
      problems.push(`${file}:${index + 1}: brand name "${spelling}" must be written "${BRAND}"`);
    }
  });
}

// ---------------------------------------------------------------------------------------------------------
// Rule 1: hard-coded UI texts

function looksLikeText(value) {
  const text = value.trim();
  if (text.length < 2 || !/[A-Za-zÄÖÜäöüß]{2,}/.test(text)) return false;
  if (/^(https?:|\/|\.|#|@|data:|[a-z]+:\/\/)/.test(text)) return false;
  if (/^[a-z0-9_.:/\-[\]]+$/.test(text) && !text.includes(" ")) return false;
  if (/^[a-z]+(-[a-z0-9]+)+( [a-z0-9\-:/[\]%.]+)*$/.test(text)) return false;
  if (/^(w-|h-|text-|bg-|flex|grid|size-|p[xytrbl]?-|m[xytrbl]?-|gap-|rounded|border|absolute|relative|fixed)/.test(text)) return false;
  return true;
}

// For a value that is a text by the name of its attribute or property: a single lower case word counts too.
function looksLikeNamedText(value) {
  const text = value.trim();
  if (!/[A-Za-zÄÖÜäöüß]{2,}/.test(text)) return false;
  if (/^[a-z][A-Za-z0-9]*(\.[A-Za-z0-9]+)+$/.test(text)) return false; // a translation key
  return !/^(https?:|\/|\.|#|@|data:|[a-z]+:\/\/)/.test(text);
}
function isInsideTranslationCall(node) {
  for (let current = node.parent; current; current = current.parent) {
    if (ts.isCallExpression(current) && ts.isIdentifier(current.expression) && current.expression.text === "t") return true;
    if (ts.isArrowFunction(current) || ts.isFunctionDeclaration(current)) return false;
  }
  return false;
}

/** Finds visible texts and brand name problems in the source of one TypeScript or TSX file. */
function inspectSource(file, code, report) {
  const kind = file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const source = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, kind);
  const lineOf = (node) => source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1;
  const ui = (node, text) => report.ui({ line: lineOf(node), text: text.replace(/\s+/g, " ").trim() });
  const brand = (node, text) => report.brand({ line: lineOf(node), text });

  const visit = (node) => {
    if (ts.isJsxText(node)) {
      const text = node.getText(source);
      if (/[A-Za-zÄÖÜäöüß]{2,}/.test(text) && text.trim()) ui(node, text);
      brand(node, text);
    } else if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      if (/\s/.test(node.text.trim())) brand(node, node.text);
      inspectStringLiteral(node);
    } else if (ts.isTemplateExpression(node)) {
      const text = [node.head.text, ...node.templateSpans.map((span) => span.literal.text)].join(" ");
      if (/\s/.test(text.trim())) brand(node, text);
    } else if (ts.isJsxAttribute(node) && node.initializer) {
      inspectAttribute(node);
    }
    ts.forEachChild(node, visit);
  };

  const inspectAttribute = (node) => {
    const name = node.name.getText(source);
    const initializer = node.initializer;
    if (!TEXT_ATTRIBUTES.has(name) || !ts.isJsxExpression(initializer) || !initializer.expression) return;
    const expression = initializer.expression;
    if (ts.isTemplateExpression(expression) || ts.isNoSubstitutionTemplateLiteral(expression)) {
      ui(node, expression.getText(source));
    }
  };

  const inspectStringLiteral = (node) => {
    const parent = node.parent;
    const text = node.text;
    if (isInsideTranslationCall(node)) return;
    if (ts.isJsxAttribute(parent) && TEXT_ATTRIBUTES.has(parent.name.getText(source))) {
      return looksLikeNamedText(text) ? ui(node, text) : undefined;
    }
    if (ts.isPropertyAssignment(parent) && parent.initializer === node && TEXT_PROPERTIES.has(parent.name.getText(source))) {
      return looksLikeNamedText(text) ? ui(node, text) : undefined;
    }
    if (!looksLikeText(text)) return;
    // A string inside a JSX expression container such as {condition ? "A" : "B"}, or inside a text attribute expression.
    for (let current = node.parent; current; current = current.parent) {
      if (ts.isJsxAttribute(current)) {
        if (TEXT_ATTRIBUTES.has(current.name.getText(source))) return ui(node, text);
        return undefined;
      }
      if (ts.isJsxExpression(current) && (ts.isJsxElement(current.parent) || ts.isJsxFragment(current.parent))) return ui(node, text);
      if (ts.isArrowFunction(current) || ts.isFunctionDeclaration(current) || ts.isBlock(current)) break;
    }
    if (ts.isCallExpression(parent) && parent.arguments.includes(node)) {
      const callee = parent.expression;
      const name = ts.isIdentifier(callee) ? callee.text : ts.isPropertyAccessExpression(callee) ? callee.name.text : "";
      const owner = ts.isPropertyAccessExpression(callee) && ts.isIdentifier(callee.expression) ? callee.expression.text : "";
      if (MESSAGE_CALLS.has(name) || (owner === "toast" && MESSAGE_PROPERTIES.has(name))) return ui(node, text);
    }
    if (ts.isNewExpression(parent) && parent.arguments?.includes(node) && ts.isIdentifier(parent.expression) && parent.expression.text.endsWith("Error")) {
      return ui(node, text);
    }
    const isFallback = ts.isBinaryExpression(parent) && parent.right === node
      && [ts.SyntaxKind.QuestionQuestionToken, ts.SyntaxKind.BarBarToken].includes(parent.operatorToken.kind);
    if (isFallback && text.includes(" ")) return ui(node, text);
    if (ts.isConditionalExpression(parent) && /^[A-Z]/.test(text) && text.includes(" ")) return ui(node, text);
    return undefined;
  };

  visit(source);
}

async function loadAllowlist() {
  const file = path.join(frontend, "scripts", "text-check-allowlist.json");
  if (!existsSync(file)) return [];
  const data = JSON.parse(await readFile(file, "utf8"));
  return Array.isArray(data.ui) ? data.ui : [];
}

function flatten(value, prefix = "", result = new Map()) {
  for (const [key, child] of Object.entries(value)) {
    const full = prefix ? `${prefix}.${key}` : key;
    if (child && typeof child === "object") flatten(child, full, result);
    else if (typeof child === "string") result.set(full, child);
  }
  return result;
}

async function main() {
  const allowlist = await loadAllowlist();
  const used = new Set();

  const sourceFiles = [
    ...(await walk(path.join(frontend, "src"), (f) => /\.tsx?$/.test(f) && !f.endsWith(".d.ts"))),
    ...(await walk(frontend, (f) => /\.tsx?$/.test(f) && !f.endsWith(".d.ts"), false)),
  ];
  for (const file of sourceFiles.sort()) {
    const name = relativeTo(frontend, file);
    inspectSource(file, await readFile(file, "utf8"), {
      ui: ({ line, text }) => {
        if (name.startsWith("src/locales/")) return;
        const entry = allowlist.findIndex((item) => item.file === name && item.text === text);
        if (entry >= 0) {
          used.add(entry);
          return;
        }
        problems.push(`${name}:${line}: hard-coded text "${text.slice(0, 90)}". Use t() and add the key to every locale file, or list it in scripts/text-check-allowlist.json with a reason.`);
      },
      brand: ({ line, text }) => {
        for (const spelling of wrongBrandSpellings(text)) {
          problems.push(`${name}:${line}: brand name "${spelling}" must be written "${BRAND}"`);
        }
      },
    });
  }

  allowlist.forEach((item, index) => {
    if (!used.has(index)) warnings.push(`warning: allowlist entry ${item.file} "${item.text}" is not used. Remove it from scripts/text-check-allowlist.json.`);
  });

  const localeDirectory = path.join(frontend, "src", "locales");
  for (const file of await walk(localeDirectory, (f) => f.endsWith(".json"), false)) {
    const name = relativeTo(frontend, file);
    for (const [key, value] of flatten(JSON.parse(await readFile(file, "utf8")))) {
      for (const spelling of wrongBrandSpellings(value)) {
        problems.push(`${name}: brand name "${spelling}" in "${key}" must be written "${BRAND}"`);
      }
    }
  }

  const textFiles = new Set(TEXT_FILES.map((file) => path.join(root, file)).filter((file) => existsSync(file)));
  for (const { directory, extension, recursive = false } of TEXT_FILE_PATTERNS) {
    for (const file of await walk(path.join(root, directory), (f) => f.endsWith(extension), recursive)) textFiles.add(file);
  }
  for (const file of [...textFiles].sort()) {
    const name = relativeTo(root, file);
    const kind = file.endsWith(".md") ? "markdown" : file.endsWith(".html") ? "html" : "yaml";
    checkProseText(name, await readFile(file, "utf8"), kind);
  }

  for (const warning of warnings) console.warn(warning);
  if (problems.length > 0) {
    for (const problem of problems) console.error(problem);
    console.error(`${problems.length} problem(s) found.`);
    process.exit(1);
  }
  console.log("No hard-coded UI texts and no wrong spelling of the product name found.");
}

await main();
