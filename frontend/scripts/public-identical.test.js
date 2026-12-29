// Identical entries on public collections, see dev-docs/public-identical-entries.md.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const root = fileURLToPath(new URL("..", import.meta.url));
let server;
let grouping;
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
  grouping = await server.ssrLoadModule("/modules/collections/grouping.ts");
  requests = await server.ssrLoadModule("/modules/collections/request-items.ts");
});
after(() => server.close());

const item = (id, group, quantity = 1, room = "", code = "") => ({ id, group, quantity, room, code });
const groupOf = ({ group }) => group;
const ids = (groups) => groups.map((items) => items.map(({ id }) => id));

test("identical ones are put together at the place of the first, the others stay alone", () => {
  const items = [item("lamp", "a"), item("drill", null), item("saw", "b"), item("lamp2", "a"), item("kit"), item("saw2", "b")];
  assert.deepEqual(ids(grouping.gather(items, groupOf)), [["lamp", "lamp2"], ["drill"], ["saw", "saw2"], ["kit"]]);
  assert.deepEqual(grouping.gather([], groupOf), []);
});

test("the pieces are the sum of the quantities", () => {
  assert.equal(grouping.piecesOf([item("a", "g"), item("b", "g", 2), item("c", "g", 6)]), 9);
  assert.equal(grouping.piecesOf([item("a", null, 0)]), 0);
  // A kit, or a page without the switch, has no quantity.
  assert.equal(grouping.piecesOf([{}]), 1);
  assert.equal(grouping.piecesOf([{ quantity: null }, { quantity: null }]), 2);
});

test("without a chosen order the pieces of a group go room by room, then by identifier", () => {
  const items = [
    item("first", "a", 1, "", "X1"), item("drill", null), item("second", "a", 1, "Workshop", "X10"),
    item("third", "a", 1, "Attic", "X3"), item("fourth", "a", 1, "Workshop", "X2"),
  ];
  const arranged = grouping.arrange(items, "en", { group: groupOf, room: ({ room }) => room, code: ({ code }) => code });
  // Rooms by name, without a room last, and X2 before X10.
  assert.deepEqual(arranged.map(({ id }) => id), ["third", "fourth", "second", "first", "drill"]);
});

test("a request names the identifier where an entry has one", () => {
  assert.equal(requests.labelled({ name: "Lamp", identifier: "Pl7ZYT" }), "Lamp (Pl7ZYT)");
  assert.equal(requests.labelled({ name: "Lamp", identifier: null }), "Lamp");
  assert.equal(requests.labelled({ name: "Camera kit" }), "Camera kit");
});

test("a group says its note once only if every piece has the same", () => {
  const noted = (...notes) => notes.map((note) => ({ note }));
  assert.equal(grouping.sharedNote(noted("Bring a card", "Bring a card")), "Bring a card");
  assert.equal(grouping.sharedNote(noted("", "")), "");
  assert.equal(grouping.sharedNote(noted("Bring a card", "")), null);
  assert.equal(grouping.sharedNote(noted("Bring a card", "Ask at the desk")), null);
});
