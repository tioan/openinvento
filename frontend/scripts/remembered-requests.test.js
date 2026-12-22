import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { beforeEach, test } from "node:test";

const STORAGE_KEY = "openinvento:remembered-loan-requests";
const MAX_REMEMBERED = 20;

// The list is a React hook. These stand-ins call it without rendering and keep what it subscribes to.
let subscription;
globalThis.reactStandIn = {
  useMemo: (compute) => compute(),
  useSyncExternalStore: (subscribe, getSnapshot) => { subscription = subscribe; return getSnapshot(); },
};
registerHooks({
  resolve: (specifier, context, nextResolve) => specifier === "react"
    ? { url: "data:text/javascript,export const { useMemo, useSyncExternalStore } = globalThis.reactStandIn", shortCircuit: true }
    : nextResolve(specifier, context),
});
const { forgetAllRequests, forgetRequest, rememberRequest, useRememberedRequests: listed } = await import(
  "../modules/collections/remembered-requests.ts"
);

let storage;

// A browser window as far as remembered-requests.ts uses it.
function openWindow(stored) {
  storage = new Map(stored === undefined ? [] : [[STORAGE_KEY, stored]]);
  globalThis.window = Object.assign(new EventTarget(), {
    localStorage: {
      getItem: (key) => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value),
      removeItem: (key) => storage.delete(key),
    },
  });
}

const denied = () => { throw new DOMException("denied", "SecurityError"); };

beforeEach(() => openWindow());

test("nothing is remembered at first", () => {
  assert.deepEqual(listed(), []);
});

test("lists remembered requests, the newest first", () => {
  assert.equal(rememberRequest("first"), true);
  assert.equal(rememberRequest("second"), true);
  assert.deepEqual(listed(), ["second", "first"]);
  assert.equal(storage.get(STORAGE_KEY), '["second","first"]');
});

test("remembering a request again moves it to the top and doesn't list it twice", () => {
  for (const token of ["first", "second", "first"]) rememberRequest(token);
  assert.deepEqual(listed(), ["first", "second"]);
});

test("beyond the limit the oldest is dropped", () => {
  const tokens = Array.from({ length: MAX_REMEMBERED + 1 }, (_, index) => `token-${index}`);
  for (const token of tokens) rememberRequest(token);
  assert.deepEqual(listed(), tokens.slice(1).reverse());
});

test("forgets one request and keeps the others", () => {
  for (const token of ["first", "second", "third"]) rememberRequest(token);
  assert.equal(forgetRequest("second"), true);
  assert.deepEqual(listed(), ["third", "first"]);
});

test("forgetting an unknown request changes nothing", () => {
  rememberRequest("first");
  assert.equal(forgetRequest("other"), true);
  assert.deepEqual(listed(), ["first"]);
});

test("nothing stays in the storage once the last request is forgotten", () => {
  rememberRequest("first");
  forgetRequest("first");
  assert.equal(storage.size, 0);

  for (const token of ["first", "second"]) rememberRequest(token);
  assert.equal(forgetAllRequests(), true);
  assert.deepEqual(listed(), []);
  assert.equal(storage.size, 0);
});

for (const [name, stored] of [
  ["text that isn't JSON", "[\"first\""],
  ["an object", '{"token":"first"}'],
  ["null", "null"],
  ["an empty string", ""],
]) {
  test(`corrupt data: ${name} counts as empty and is replaced`, () => {
    openWindow(stored);
    assert.deepEqual(listed(), []);
    assert.equal(rememberRequest("new"), true);
    assert.equal(storage.get(STORAGE_KEY), '["new"]');
  });
}

test("corrupt data: only values that can be tokens are listed", () => {
  openWindow(JSON.stringify(["good_1-A", 7, null, "", "../admin", "a b", ["nested"], "good2"]));
  assert.deepEqual(listed(), ["good_1-A", "good2"]);
});

test("without access to the storage the list is empty and nothing throws", () => {
  Object.defineProperty(window, "localStorage", { get: denied });
  assert.deepEqual(listed(), []);
  assert.equal(rememberRequest("first"), false);
  assert.equal(forgetAllRequests(), false);
});

test("reports when the browser refuses to store, for example because the storage is full", () => {
  rememberRequest("first");
  let changes = 0;
  subscription(() => { changes += 1; });
  window.localStorage.setItem = denied;
  assert.equal(rememberRequest("second"), false);
  assert.deepEqual(listed(), ["first"]);
  assert.equal(changes, 0);
});

test("the list follows changes in this tab and in others until it unsubscribes", () => {
  listed();
  let changes = 0;
  const unsubscribe = subscription(() => { changes += 1; });
  rememberRequest("first");
  forgetRequest("first");
  assert.equal(changes, 2);
  window.dispatchEvent(new Event("storage"));
  assert.equal(changes, 3);
  unsubscribe();
  rememberRequest("second");
  window.dispatchEvent(new Event("storage"));
  assert.equal(changes, 3);
});
