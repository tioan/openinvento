// Labels that were printed in advance: why a scan found nothing, the addresses of the assignment, and what is sent.
import assert from "node:assert/strict";
import { after, before, beforeEach, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const root = fileURLToPath(new URL("..", import.meta.url));
const inventory = { uuid: "workshop", name: "Workshop" };
const freeLabel = { code: "label_unassigned", detail: "This label isn't assigned yet.", params: { code: "G65JJKSJ", inventory } };
let server;
let scanCode;
let assignment;
let scanActions;
let changeText;
let inventoryApi;
let ApiError;
let requests;
let answer;

before(async () => {
  // Vite reads the TypeScript sources with their "@/" imports. Nothing is built or served.
  server = await createServer({
    configFile: false,
    root,
    logLevel: "silent",
    appType: "custom",
    server: { middlewareMode: true, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    resolve: { alias: { "@": fileURLToPath(new URL("../src", import.meta.url)) } },
  });
  // As much of a browser as loading the modules and sending requests need.
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: { getItem: () => null, setItem: () => {} } });
  globalThis.document = { cookie: "csrftoken=test", documentElement: {} };
  scanCode = await server.ssrLoadModule("/src/utils/scan-code.ts");
  assignment = await server.ssrLoadModule("/src/utils/label-assignment.ts");
  scanActions = await server.ssrLoadModule("/src/utils/scan-actions.ts");
  ({ changeText } = await server.ssrLoadModule("/src/utils/history.ts"));
  ({ inventoryApi } = await server.ssrLoadModule("/src/utils/api/inventory.ts"));
  ({ ApiError } = await server.ssrLoadModule("/src/utils/api/base.ts"));
  const { default: i18n } = await server.ssrLoadModule("/src/i18n.ts");
  await i18n.changeLanguage("en");
  // Requests to the own origin ask where the page is.
  globalThis.window = { location: new URL("https://inventory.example/app/assign-label/G65JJKSJ"), dispatchEvent: () => {} };
  globalThis.fetch = async (url, init) => {
    if (init.method === "GET") return Response.json([]);
    requests.push({ url, method: init.method, body: init.body });
    return Response.json(answer.body, { status: answer.status });
  };
});
after(() => server.close());
beforeEach(() => { requests = []; answer = { status: 200, body: { uuid: "saved" } }; });

const t = (key, values) => values ? `${key} ${JSON.stringify(values)}` : key;

test("a lookup says whether a code is unknown or its label is still free", async () => {
  answer = { status: 404, body: freeLabel };
  const free = await scanCode.lookupScannedCode("https://inventory.example/i/G65JJKSJ", "home").catch((reason) => reason);
  assert.deepEqual(scanCode.getNotFoundReason(free), { kind: "label_unassigned", code: "G65JJKSJ", inventory });
  // Places that only show the message still say what is the matter.
  assert.match(free.message, /G65J-JKSJ/);

  answer = { status: 404, body: { code: "code_not_found", detail: "No inventory item was found for this code." } };
  const unknown = await scanCode.lookupScannedCode("G65JJKSJ", "home").catch((reason) => reason);
  assert.deepEqual(scanCode.getNotFoundReason(unknown), { kind: "unknown" });
});

test("a lookup that failed for another reason has no reason for finding nothing", () => {
  assert.equal(scanCode.getNotFoundReason(new TypeError("Failed to fetch")), null);
  assert.equal(scanCode.getNotFoundReason(new ApiError("Bad gateway", "", 502)), null);
  assert.equal(scanCode.getNotFoundReason(new ApiError("Not found", { code: "not_found" }, 404)), null);
});

test("the address of the assignment keeps what the scanner goes on with", () => {
  assert.equal(assignment.assignLabelPath("G65JJKSJ"), "/app/assign-label/G65JJKSJ");
  const path = assignment.assignLabelPath("G65JJKSJ", { place: "box", external: true });
  assert.equal(path, "/app/assign-label/G65JJKSJ?place=box&scanner=external");
  assert.deepEqual(assignment.readSeries(new URL(path, "https://inventory.example").searchParams), { place: "box", external: true });
});

test("a new article starts in the place that is being filled", () => {
  const { newArticlePath } = assignment;
  assert.equal(newArticlePath("G65JJKSJ", null), "/app/articles/new?label=G65JJKSJ");
  assert.equal(newArticlePath("G65JJKSJ", { uuid: "hall", type: "area" }, { place: "hall" }), "/app/areas/hall/articles/new?label=G65JJKSJ&place=hall");
  assert.equal(
    newArticlePath("G65JJKSJ", { uuid: "box", type: "box", area: "hall", shelf: "rack" }, { place: "box" }),
    "/app/areas/hall/articles/new?label=G65JJKSJ&box=box&place=box",
  );
  assert.equal(
    newArticlePath("G65JJKSJ", { uuid: "rack", type: "shelf", area: "hall" }, { place: "rack" }),
    "/app/areas/hall/articles/new?label=G65JJKSJ&shelf=rack&place=rack",
  );
});

test("a new box starts in the place that is being filled", () => {
  assert.deepEqual(assignment.locationIn({ uuid: "hall", type: "area" }), { area: "hall", shelf: null, parent_box: null });
  assert.deepEqual(assignment.locationIn({ uuid: "rack", type: "shelf", area: "hall" }), { area: "hall", shelf: "rack", parent_box: null });
  assert.deepEqual(assignment.locationIn({ uuid: "box", type: "box", area: "hall", shelf: "rack" }), { area: "hall", shelf: "rack", parent_box: "box" });
});

test("only what may be in a place is offered for it", () => {
  const offered = (place) => ["article", "box", "shelf", "area"].filter((type) => scanActions.fitsInto(type, place));
  assert.deepEqual(offered("box"), ["article", "box"]);
  assert.deepEqual(offered("shelf"), ["article", "box"]);
  assert.deepEqual(offered("area"), ["article", "box", "shelf", "area"]);
});

test("a new entry takes the label and the template in the same request", async () => {
  await inventoryApi.create("boxes", { name: "Box", inventory: "workshop", area: "hall", shelf: null, parent_box: "outer", template: "small", label_code_input: "G65JJKSJ" });
  assert.equal(requests.length, 1);
  assert.deepEqual(JSON.parse(requests[0].body), {
    name: "Box", inventory: "workshop", type: "box", parent: "outer", template: "small", label_code_input: "G65JJKSJ",
  });

  requests = [];
  const form = new FormData();
  form.append("name", "Drill");
  form.append("area", "hall");
  form.append("template", "tool");
  form.append("label_code_input", "G65JJKSJ");
  await inventoryApi.create("articles", form);
  assert.equal(requests.length, 1);
  assert.deepEqual(Object.fromEntries(requests[0].body), { name: "Drill", template: "tool", label_code_input: "G65JJKSJ", type: "article", parent: "hall" });
});

test("without a label nothing about one is sent", async () => {
  await inventoryApi.create("areas", { name: "Hall", parent: null, label_code_input: undefined });
  assert.equal("label_code_input" in JSON.parse(requests[0].body), false);
});

test("assigning and detaching name the label in the address", async () => {
  await inventoryApi.assignLabel("G65JJKSJ", "drill");
  await inventoryApi.unassignLabel("G65JJKSJ", "drill");
  assert.deepEqual(requests.map(({ url, method, body }) => [method, url, body]), [
    ["POST", "/api/codes/labels/G65JJKSJ/assign/", '{"entry":"drill"}'],
    ["POST", "/api/codes/labels/G65JJKSJ/unassign/", '{"entry":"drill"}'],
  ]);
});

test("a voided label has a message of its own in the forms", async () => {
  answer = { status: 404, body: { code: "code_not_found", detail: "No inventory item was found for this code." } };
  const voided = await inventoryApi.assignLabel("G65JJKSJ", "drill").catch((reason) => reason);
  assert.equal(assignment.labelErrorMessage(t, voided, "failed"), "assignLabel.gone");

  answer = { status: 409, body: { code: "label_already_used", detail: "server text" } };
  const used = await inventoryApi.assignLabel("G65JJKSJ", "drill").catch((reason) => reason);
  assert.match(assignment.labelErrorMessage(t, used, "failed"), /another entry/);
});

test("an entry whose answer got lost is found by its label instead of being created twice", async () => {
  const drill = { uuid: "drill", name: "Drill", type: "article" };
  const lost = () => Promise.reject(new TypeError("Failed to fetch"));
  const create = (request, code = "G65JJKSJ") => assignment.createWithLabel(code, { name: "Drill", type: "article" }, request);
  assert.deepEqual(await create(async () => drill), drill);
  assert.equal(requests.length, 0);

  answer = { status: 200, body: { matches: [{ ...drill, inventory, matched_by: "label_code" }] } };
  assert.deepEqual(await create(lost), drill);
  // The next try after an answer that got lost.
  const used = () => Promise.reject(new ApiError("used", { code: "label_already_used" }, 409));
  assert.deepEqual(await create(used), drill);
  await assert.rejects(create(lost, null), TypeError);
  await assert.rejects(create(() => Promise.reject(new ApiError("Bad name", {}, 400))), /Bad name/);

  // On something else, or still free.
  answer.body.matches[0].name = "Saw";
  await assert.rejects(create(used), /used/);
  answer = { status: 404, body: freeLabel };
  const failed = await create(lost).catch((reason) => reason);
  assert.equal(assignment.labelErrorMessage(t, failed, "failed"), "scanActions.errors.noAnswer");
});

test("the history shows label codes as they are printed", () => {
  const change = (before, after) => changeText({ field: "label_code", before, after }, t, "en");
  assert.equal(change(null, "G65JJKSJ"), 'history.changed {"field":"history.fields.label_code","before":"–","after":"G65J-JKSJ"}');
  assert.equal(change("G65JJKSJ", null), 'history.changed {"field":"history.fields.label_code","before":"G65J-JKSJ","after":"–"}');
});
