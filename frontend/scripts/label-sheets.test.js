// Sticker sheets for labels: what is sent for a format, what is wrong with typed measures, and what the browser remembers.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const herma = {
  id: "herma-10107", name: "Herma 10107", kind: "sheet", page_width: 210, page_height: 297, columns: 6, rows: 11,
  label_width: 25.4, label_height: 25.4, left: 16.1, top: 8.8, pitch_x: 30.48, pitch_y: 25.4, similar: [], measured: false,
};
const roll = { ...herma, id: "roll-dk11209", kind: "roll", page_width: 62, page_height: 29, columns: 1, rows: 1 };
const size = { min: 10, max: 450 };
const formats = {
  formats: [herma, roll],
  own: {
    page_width: size, page_height: size, columns: { min: 1, max: 1000 }, rows: { min: 1, max: 1000 },
    label_width: { min: 8, max: 450 }, label_height: { min: 8, max: 450 },
    left: { min: 0, max: 450 }, top: { min: 0, max: 450 }, pitch_x: { min: 0, max: 450 }, pitch_y: { min: 0, max: 450 },
  },
  max_shift: 10,
};
const own = {
  page_width: "210", page_height: "297", columns: "3", rows: "8", label_width: "70", label_height: "37",
  left: "0", top: "0.5", pitch_x: "", pitch_y: "",
};
const settings = { format: "", shifts: {}, own };

let server;
let sheets;
let store;
let batches;
let stored;
let storageFails = false;

before(async () => {
  server = await createServer({
    configFile: false,
    root: fileURLToPath(new URL("..", import.meta.url)),
    logLevel: "silent",
    appType: "custom",
    server: { middlewareMode: true, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    resolve: { alias: { "@": fileURLToPath(new URL("../src", import.meta.url)) } },
  });
  const storage = {
    getItem: (key) => {
      if (storageFails) throw new Error("blocked");
      return key === "openinvento:label-sheets" ? stored ?? null : null;
    },
    setItem: (key, value) => {
      if (storageFails) throw new Error("blocked");
      if (key === "openinvento:label-sheets") stored = value;
    },
  };
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: storage });
  globalThis.window = { localStorage: storage, location: new URL("http://localhost/") };
  globalThis.document = { cookie: "csrftoken=test", documentElement: {} };
  stored = JSON.stringify({ format: "roll-dk11209", shifts: { "herma-10107": { right: "0.5", down: 3 } }, own: { columns: "4", rows: null } });
  sheets = await server.ssrLoadModule("/src/utils/sheet-options.ts");
  store = await server.ssrLoadModule("/src/utils/sheet-settings.ts");
  batches = await server.ssrLoadModule("/src/utils/api/label-batches.ts");
});

after(() => server.close());

const read = (changes) => sheets.readSheetOptions({ formats, format: herma, settings, start: "1", ...changes });

test("a format is sent with its start position and its own correction", () => {
  const shifts = { "herma-10107": { right: "0.5", down: "-1,2" }, "roll-dk11209": { right: "9", down: "9" } };
  const { options, perPage, problems } = read({ settings: { ...settings, shifts }, start: "5" });
  assert.deepEqual(options, { format: "herma-10107", start: 5, shift_right: 0.5, shift_down: -1.2 });
  assert.equal(perPage, 66);
  assert.deepEqual(problems, {});
});

test("a roll has no start position", () => {
  const { options, problems } = read({ format: roll, start: "7" });
  assert.equal(options.start, 1);
  assert.deepEqual(problems, {});
});

test("wrong start positions and corrections are named", () => {
  assert.deepEqual(read({ start: "67" }).problems, { start: { code: "range", min: 1, max: 66 } });
  assert.deepEqual(read({ start: "" }).problems, { start: { code: "number" } });
  assert.deepEqual(read({ start: "1.5" }).problems, { start: { code: "whole" } });
  const shifts = { "herma-10107": { right: "11", down: "0.25" } };
  assert.deepEqual(read({ settings: { ...settings, shifts } }).problems, {
    shift_right: { code: "range", min: -10, max: 10 }, shift_down: { code: "tenth" },
  });
  // An empty correction is none.
  assert.equal(read({ settings: { ...settings, shifts: { "herma-10107": { right: "", down: "" } } } }).options.shift_right, 0);
});

test("an own format without distances has no gap between its labels", () => {
  const { options, perPage, problems } = read({ format: null });
  assert.deepEqual(problems, {});
  assert.equal(perPage, 24);
  assert.equal(options.format, "own");
  assert.deepEqual([options.own.pitch_x, options.own.pitch_y], [70, 37]);
});

test("measures that can't be right are named", () => {
  const problemsOf = (changes) => read({ format: null, settings: { ...settings, own: { ...own, ...changes } } }).problems;
  assert.deepEqual(problemsOf({ columns: "4" }), { columns: { code: "tooWide" } });
  assert.deepEqual(problemsOf({ rows: "9" }), { rows: { code: "tooHigh" } });
  assert.deepEqual(problemsOf({ pitch_x: "60" }), { pitch_x: { code: "overlap" } });
  assert.deepEqual(problemsOf({ label_width: "" }), { label_width: { code: "number" } });
  assert.deepEqual(problemsOf({ label_height: "5" }), { label_height: { code: "range", min: 8, max: 450 } });
  assert.deepEqual(problemsOf({ rows: "400" }).rows.code, "tooHigh");
  assert.equal(read({ format: null, settings: { ...settings, own: { ...own, columns: "2.5" } } }).perPage, null);
});

test("full sheets count from the start position and stay within a batch", () => {
  assert.equal(sheets.labelsOnSheets(1, 66, 5), 62);
  assert.equal(sheets.maxSheets(66, 1), 7);
  assert.equal(sheets.maxSheets(66, 30), 8);
  assert.ok(sheets.labelsOnSheets(sheets.maxSheets(66, 30), 66, 30) <= 500);
  assert.equal(sheets.maxSheets(800, 1), 1);
});

test("the browser remembers the paper, whatever is stored and also without storage", () => {
  const read = store.getSheetSettings();
  assert.equal(read.format, "roll-dk11209");
  assert.deepEqual(read.shifts, { "herma-10107": { right: "0.5", down: "0" } });
  assert.deepEqual([read.own.columns, read.own.rows, read.own.page_width], ["4", "", "210"]);
  let calls = 0;
  const unsubscribe = store.subscribeToSheetSettings(() => { calls += 1; });
  store.saveSheetSettings({ format: "own" });
  assert.equal(JSON.parse(stored).format, "own");
  storageFails = true;
  store.saveSheetSettings({ format: "herma-10107" });
  storageFails = false;
  assert.equal(store.getSheetSettings().format, "herma-10107");
  assert.equal(calls, 2);
  unsubscribe();
});

test("labels for tape go on where the header says", async () => {
  const requests = [];
  const answers = ["57", null];
  globalThis.fetch = async (url, { body }) => {
    requests.push([url, JSON.parse(body)]);
    const next = answers.shift();
    return new Response("zip", { headers: { "content-type": "application/zip", ...(next && { "X-Next-After": next }) } });
  };
  const tape = { media: "tze-36-360", layout: "large" };
  assert.equal((await batches.labelBatchesApi.tape("b1", tape, null)).next, 57);
  assert.equal((await batches.labelBatchesApi.tape("b1", tape, 57)).next, null);
  assert.deepEqual(requests, [
    ["/api/codes/batches/b1/sheet/", { paper: "tape", ...tape }],
    ["/api/codes/batches/b1/sheet/", { paper: "tape", ...tape, after: 57 }],
  ]);
});
