// Areas inside areas: the paths and the tree, what can be kept when an area is deleted, and what saving sends.
import assert from "node:assert/strict";
import { after, before, beforeEach, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const root = fileURLToPath(new URL("..", import.meta.url));
let server;
let areaUtils;
let inventoryApi;
let requests;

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
  // As much of a browser as loading the modules and saving an entry need.
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: { getItem: () => null, setItem: () => {} } });
  globalThis.document = { cookie: "csrftoken=test", documentElement: {} };
  areaUtils = await server.ssrLoadModule("/src/utils/areas.ts");
  ({ inventoryApi } = await server.ssrLoadModule("/src/utils/api/inventory.ts"));
  // Requests to the own origin ask where the page is.
  globalThis.window = { location: new URL("https://inventory.example/app/areas") };
  globalThis.fetch = async (url, init) => {
    if (init.method !== "GET") requests.push({ url, body: init.body });
    return new Response(JSON.stringify(init.method === "GET" ? [] : { uuid: "saved" }), {
      headers: { "content-type": "application/json" },
    });
  };
});
after(() => server.close());
beforeEach(() => { requests = []; });

const entry = (uuid, type, parent = null, name = uuid) => ({ uuid, type, parent, name });
const area = (uuid, parent = null, name = uuid) => entry(uuid, "area", parent, name);

test("area options are paths in tree order, siblings by name", () => {
  const areas = [
    area("make", "space", "Make"),
    area("shed", null, "Shed"),
    area("bench", "hack", "Bench"),
    area("space", null, "Space"),
    area("hack", "space", "Hack"),
    area("rack10", "shed", "Rack 10"),
    area("rack2", "shed", "Rack 2"),
  ];

  assert.deepEqual(
    areaUtils.getAreaOptions(areas).map(({ label, depth }) => [label, depth]),
    [
      ["Shed", 0],
      ["Shed / Rack 2", 1],
      ["Shed / Rack 10", 1],
      ["Space", 0],
      ["Space / Hack", 1],
      ["Space / Hack / Bench", 2],
      ["Space / Make", 1],
    ],
  );
});

test("areas inside areas with the same name stay with their own parent", () => {
  const areas = [area("a", null, "Room"), area("b", null, "Room"), area("z", "a", "Z"), area("y", "b", "Y")];

  assert.deepEqual(areaUtils.getAreaOptions(areas).map((option) => option.area.uuid), ["a", "z", "b", "y"]);
});

test("a path ends at an area that is missing from the list, and a cycle does not hang", () => {
  assert.deepEqual(areaUtils.getAreaOptions([area("hack", "gone")]).map((option) => option.label), ["hack"]);
  assert.equal(areaUtils.getAreaOptions([area("a", "b"), area("b", "a")]).length, 2);
});

test("an area can't get itself or an area inside it as parent", () => {
  const areas = [area("space"), area("hack", "space"), area("bench", "hack"), area("shed")];

  assert.deepEqual(areaUtils.getParentAreaOptions(areas, "hack").map((option) => option.area.uuid), ["shed", "space"]);
  assert.equal(areaUtils.getParentAreaOptions(areas).length, 4);
});

test("the contents of an area are counted on every level", () => {
  const entries = [
    area("space"),
    area("hack", "space"),
    entry("shelf", "shelf", "hack"),
    entry("box", "box", "shelf"),
    entry("screw", "article", "box"),
    entry("note", "article", "space"),
  ];

  const contents = areaUtils.getAreaContents("space", entries);

  assert.deepEqual(
    [contents.areas, contents.shelves, contents.boxes, contents.articles, contents.total],
    [1, 1, 1, 2, 5],
  );
  assert.equal(contents.parent, null);
});

test("the contents can be kept if everything directly in the area may be one level up", () => {
  const canKeep = (entries) => areaUtils.getAreaContents("deleted", entries).canKeep;
  // Below the top level anything may move up.
  assert.equal(canKeep([area("deleted", "space"), entry("shelf", "shelf", "deleted"), entry("box", "box", "deleted")]), true);
  // At the top level only areas and articles can be.
  assert.equal(canKeep([area("deleted"), area("inner", "deleted"), entry("note", "article", "deleted")]), true);
  assert.equal(canKeep([area("deleted"), entry("shelf", "shelf", "deleted")]), false);
  assert.equal(canKeep([area("deleted"), entry("box", "box", "deleted")]), false);
  // What is deeper inside stays where it is.
  assert.equal(canKeep([area("deleted"), area("inner", "deleted"), entry("shelf", "shelf", "inner")]), true);
});

const sent = () => JSON.parse(requests[0].body);

test("saving an area without a parent keeps the one it has", async () => {
  await inventoryApi.update("areas", "hack", { name: "Hack" });

  assert.deepEqual(sent(), { name: "Hack", type: "area" });
});

test("a chosen parent is sent, also the top level", async () => {
  await inventoryApi.update("areas", "hack", { parent: "shed" });
  assert.deepEqual(sent(), { parent: "shed", type: "area" });

  requests = [];
  await inventoryApi.update("areas", "hack", { parent: null });
  assert.deepEqual(sent(), { parent: null, type: "area" });

  requests = [];
  await inventoryApi.create("areas", { name: "Bench", parent: "hack" });
  assert.deepEqual(sent(), { name: "Bench", parent: "hack", type: "area" });
});

test("an empty parent of an area reaches the backend in form data", async () => {
  const payload = new FormData();
  payload.append("parent", "");
  await inventoryApi.update("areas", "hack", payload);
  assert.deepEqual(requests[0].body.getAll("parent"), [""]);

  requests = [];
  const rename = new FormData();
  rename.append("name", "Hack");
  await inventoryApi.update("areas", "hack", rename);
  assert.deepEqual(requests[0].body.getAll("parent"), []);
});

test("the other types get their parent from their location as before", async () => {
  await inventoryApi.update("boxes", "box", { name: "Box" });
  assert.deepEqual(sent(), { name: "Box", type: "box" });

  requests = [];
  await inventoryApi.update("shelves", "shelf", { area: "hack" });
  assert.deepEqual(sent(), { parent: "hack", type: "shelf" });

  requests = [];
  const article = new FormData();
  article.append("area", "");
  await inventoryApi.update("articles", "article", article);
  assert.deepEqual(requests[0].body.getAll("parent"), [""]);
});
