// Rooms and the table of public pages, see dev-docs/public-rooms-and-table.md.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const root = fileURLToPath(new URL("..", import.meta.url));
let server;
let rooms;
let filtering;
let table;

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
  // As much of a browser as setting up the translations needs.
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: { getItem: () => null, setItem: () => {} } });
  globalThis.document = { documentElement: {} };
  rooms = await server.ssrLoadModule("/src/components/filtered-list/rooms.ts");
  filtering = await server.ssrLoadModule("/src/components/filtered-list/filters.ts");
  table = await server.ssrLoadModule("/modules/collections/table.ts");
});
after(() => server.close());

// Parents before their children, as the answer of a public page has them.
const AREAS = [
  { id: "barn", name: "Barn", parent: null },
  { id: "bstudio", name: "Studio", parent: "barn" },
  { id: "house", name: "House", parent: null },
  { id: "hstudio", name: "Studio", parent: "house" },
  { id: "kitchen", name: "Kitchen", parent: "house" },
];

const item = (area, tags = []) => [{ manufacturer: null, category: null, tags, rooms: rooms.roomsOf(area, AREAS) }];
const ITEMS = () => [item("bstudio", ["Wood"]), item("hstudio"), item("kitchen", ["Wood"]), item("house"), item(null, ["Wood"])];

const choose = (changes) => ({ ...filtering.NO_FILTERS, ...changes });
const counts = (options) => options.map(({ name, count }) => [name, count]);

test("an item is in its area and in all around it", () => {
  assert.deepEqual(rooms.roomsOf("kitchen", AREAS), ["kitchen", "house"]);
  assert.deepEqual(rooms.roomsOf(null, AREAS), []);
  assert.deepEqual(rooms.roomsOf("gone", AREAS), []);
});

test("labels name the rooms above only where a name alone isn't enough", () => {
  const labels = rooms.roomLabels(AREAS);
  assert.equal(labels.get("kitchen"), "Kitchen");
  assert.equal(labels.get("bstudio"), "Barn › Studio");
  assert.equal(labels.get("hstudio"), "House › Studio");
  assert.equal(rooms.roomPaths(AREAS).get("kitchen"), "House › Kitchen");
});

test("a room includes the rooms inside it, and several widen the choice", () => {
  const found = (keys) => ITEMS().filter((values) => filtering.matchesFilters(values, choose({ room: keys }))).length;
  assert.equal(found([]), 5);
  assert.equal(found(["house"]), 3);
  assert.equal(found(["kitchen", "bstudio"]), 2);
});

test("the buttons are in tree order and count what fits the other filters", () => {
  const all = ITEMS();
  const options = filtering.filterOptions(all, all, choose({}), AREAS);
  assert.deepEqual(counts(options.room), [["Barn", 1], ["Barn › Studio", 1], ["House", 3], ["House › Studio", 1], ["Kitchen", 1]]);
  const tagged = filtering.filterOptions(all, all, choose({ tag: ["wood"] }), AREAS);
  assert.deepEqual(counts(tagged.room), [["Barn", 1], ["Barn › Studio", 1], ["House", 1], ["Kitchen", 1]]);
  // A chosen one stays, so that it can be taken back.
  const chosen = filtering.filterOptions(all, all, choose({ tag: ["wood"], room: ["hstudio"] }), AREAS);
  assert.ok(chosen.room.some(({ key, count }) => key === "hstudio" && count === 0));
  // "All" counts regardless of the room.
  assert.equal(filtering.countWithout(all, choose({ tag: ["wood"], room: ["barn"] }), "room"), 3);
});

test("without areas there is nothing to choose", () => {
  const plain = [[{ manufacturer: null, category: null, tags: [] }]];
  assert.deepEqual(filtering.filterOptions(plain, plain, choose({})).room, []);
});

test("one and the same article of a kit has to fit", () => {
  const kit = [...item("kitchen"), ...item("bstudio", ["Wood"])];
  assert.ok(filtering.matchesFilters(kit, choose({ room: ["kitchen"] })));
  assert.ok(!filtering.matchesFilters(kit, choose({ room: ["kitchen"], tag: ["wood"] })));
});

test("the address has names, or the id where a name isn't unique", () => {
  const all = ITEMS();
  const filters = choose({ room: ["kitchen", "hstudio"] });
  const params = new URLSearchParams();
  filtering.writeFilters(params, filters, filtering.filterOptions(all, all, filters, AREAS));
  assert.deepEqual(params.getAll("room"), ["Kitchen", "hstudio"]);
  assert.deepEqual(filtering.readFilters(params, all, AREAS).room, ["kitchen", "hstudio"]);
  const typed = new URLSearchParams("room=KITCHEN&room=Studio&room=nowhere&room=barn");
  assert.deepEqual(filtering.readFilters(typed, all, AREAS).room, ["kitchen", "barn"]);
});

const row = (name, { room = null, tags = [], status = null } = {}) => ({
  id: name, name, tags, status,
  rooms: rooms.roomsOf(room, AREAS).slice(0, 1).map((id) => ({ label: rooms.roomLabels(AREAS).get(id), path: rooms.roomPaths(AREAS).get(id) })),
});

const ROWS = () => [
  row("Saw 10", { room: "kitchen", status: "available" }),
  row("Saw 2", { room: "bstudio", tags: ["Wood"], status: "lent_out" }),
  row("Axe", { status: "available" }),
  row("Drill", { room: "hstudio", tags: ["Loud", "Wood"] }),
];

const sorted = (value) => table.sortRows(ROWS(), table.readSort(value), "en").map(({ name }) => name);

test("a column sorts both ways, with what has no value last", () => {
  assert.deepEqual(sorted(null), ["Saw 10", "Saw 2", "Axe", "Drill"]);
  assert.deepEqual(sorted("name"), ["Axe", "Drill", "Saw 2", "Saw 10"]);
  assert.deepEqual(sorted("-name"), ["Saw 10", "Saw 2", "Drill", "Axe"]);
  // By the whole path: the barn before the house.
  assert.deepEqual(sorted("room"), ["Saw 2", "Saw 10", "Drill", "Axe"]);
  assert.deepEqual(sorted("-room"), ["Drill", "Saw 10", "Saw 2", "Axe"]);
  assert.deepEqual(sorted("tags"), ["Drill", "Saw 2", "Axe", "Saw 10"]);
  assert.deepEqual(sorted("status"), ["Axe", "Saw 10", "Saw 2", "Drill"]);
});

test("a click on a heading goes up, down and back", () => {
  const next = (value, column) => table.sortParam(table.nextSort(table.readSort(value), column));
  assert.equal(next(null, "room"), "room");
  assert.equal(next("room", "room"), "-room");
  assert.equal(next("-room", "room"), null);
  assert.equal(next("-room", "name"), "name");
  assert.equal(table.readSort("price"), null);
  assert.equal(table.readStatus("lent_out"), "lent_out");
  assert.equal(table.readStatus("sold"), null);
});

test("a column without any value isn't shown", () => {
  assert.deepEqual(table.shownColumns(ROWS()), ["name", "room", "tags", "status"]);
  assert.deepEqual(table.shownColumns([row("Axe")]), ["name"]);
});

// The boxes of the area release list, in tree order.
const BOXES = [
  { uuid: "house", depth: 0 },
  { uuid: "cellar", depth: 1 },
  { uuid: "shelf-room", depth: 2 },
  { uuid: "kitchen", depth: 1 },
  { uuid: "barn", depth: 0 },
];
const ticked = (chosen) => [...chosen].sort();

test("a click ticks only the clicked box, Shift gives the range since the last click", () => {
  assert.deepEqual(filtering.tick(BOXES, [], 0, true, false, null), ["house"]);
  assert.deepEqual(filtering.tick(BOXES, ["house", "barn"], 4, false, false, 0), ["house"]);
  assert.deepEqual(ticked(filtering.tick(BOXES, ["cellar"], 4, true, true, 1)), ["barn", "cellar", "kitchen", "shelf-room"]);
});

test("Shift on an area ticks everything below it, not the area, and takes it back again", () => {
  const below = filtering.tick(BOXES, ["barn"], 0, true, true, 4);
  assert.deepEqual(ticked(below), ["barn", "cellar", "kitchen", "shelf-room"]);
  assert.deepEqual(filtering.tick(BOXES, below, 0, true, true, 0), ["barn"]);
  // Partly ticked: all of them. A ticked area stays ticked.
  assert.deepEqual(ticked(filtering.tick(BOXES, ["house", "kitchen"], 0, false, true, null)), ["cellar", "house", "kitchen", "shelf-room"]);
  assert.deepEqual(filtering.tick(BOXES, [], 1, true, true, null), ["shelf-room"]);
});

test("without areas below, Shift is the range, also in a list that is no tree", () => {
  assert.deepEqual(ticked(filtering.tick(BOXES, [], 4, true, true, 3)), ["barn", "kitchen"]);
  assert.deepEqual(ticked(filtering.tick([{ uuid: "a" }, { uuid: "b" }, { uuid: "c" }], [], 2, true, true, 0)), ["a", "b", "c"]);
});
