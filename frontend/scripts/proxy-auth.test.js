import assert from "node:assert/strict";
import { beforeEach, mock, test } from "node:test";

const ORIGIN = "https://inventory.example";
const networkError = new TypeError("Failed to fetch");

let page;
let proxyAuth;
let loads = 0;

// A browser page as far as proxy-auth.ts uses it. Opening another one with the same storage is a page load in the same
// tab, which starts over with its own instance of the module.
async function openPage(path, storage = new Map()) {
  const target = new EventTarget();
  page = { target, storage, steps: [], asked: 0 };
  const location = new URL(path, ORIGIN);
  location.reload = () => page.steps.push("reload");
  globalThis.window = Object.assign(target, {
    location,
    sessionStorage: { getItem: (key) => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) },
  });
  const registration = { unregister: async () => { page.steps.push("unregister"); return true; } };
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: { serviceWorker: { getRegistration: async () => registration } },
  });
  proxyAuth = await import(`../src/utils/api/proxy-auth.ts?page=${loads++}`);
  target.addEventListener(proxyAuth.PROXY_LOGIN_REQUIRED_EVENT, () => { page.asked += 1; });
  proxyAuth.initProxyAuth();
}

// The first request fails like a cross-origin redirect without CORS headers, the probe gets the given answer.
function mockFetch(probe) {
  globalThis.fetch = mock.fn(async (_url, init) => {
    if (init?.redirect !== "manual") throw networkError;
    if (probe instanceof Error) throw probe;
    return probe;
  });
}

const redirected = { type: "opaqueredirect" };
const settle = () => new Promise((resolve) => setTimeout(resolve, 5));

beforeEach(async () => {
  await openPage("/app/areas");
  mockFetch(redirected);
});

test("an untouched page goes to the login once and keeps the calls pending", async () => {
  let settled = 0;
  for (const path of ["/api/modules/", "/api/sidebar/"]) {
    proxyAuth.withProxyAuth(path).finally(() => { settled += 1; }).catch(() => {});
  }
  await settle();
  assert.deepEqual(page.steps, ["unregister", "reload"]);
  assert.equal(settled, 0);
  assert.equal(page.asked, 0);
});

test("a touched page asks instead of leaving", async () => {
  window.dispatchEvent(new Event("input"));
  await assert.rejects(proxyAuth.withProxyAuth("/api/entries/", { method: "POST" }), (error) => error !== networkError);
  assert.deepEqual(page.steps, []);
  assert.equal(page.asked, 1);
  await proxyAuth.startProxyLogin();
  assert.deepEqual(page.steps, ["unregister", "reload"]);
});

test("input on an earlier page does not count for the next one", async () => {
  window.dispatchEvent(new Event("pointerdown"));
  window.location.pathname = "/app/settings";
  void proxyAuth.withProxyAuth("/api/modules/");
  await settle();
  assert.deepEqual(page.steps, ["unregister", "reload"]);
});

test("the probe is a GET that does not follow redirects", async () => {
  window.dispatchEvent(new Event("input"));
  await assert.rejects(proxyAuth.withProxyAuth("/api/entries/", { method: "POST", body: "{}" }));
  const [url, init] = globalThis.fetch.mock.calls[1].arguments;
  assert.equal(url, "/api/entries/");
  assert.equal(init.method, undefined);
  assert.equal(init.body, undefined);
  assert.equal(init.redirect, "manual");
});

for (const [name, probe] of [
  ["offline or with the server down", networkError],
  ["when the server answers the probe", { type: "basic" }],
]) {
  test(`keeps the original error ${name}`, async () => {
    mockFetch(probe);
    await assert.rejects(proxyAuth.withProxyAuth("/api/modules/"), networkError);
    assert.deepEqual(page.steps, []);
    assert.equal(page.asked, 0);
  });
}

test("does not probe after an aborted request", async () => {
  const aborted = new DOMException("Aborted", "AbortError");
  globalThis.fetch = mock.fn(async () => { throw aborted; });
  await assert.rejects(proxyAuth.withProxyAuth("/api/modules/"), aborted);
  assert.equal(globalThis.fetch.mock.callCount(), 1);
});

test("asks when input starts while the service worker is being unregistered", async () => {
  let unregistered;
  navigator.serviceWorker.getRegistration = async () => ({ unregister: () => new Promise((resolve) => { unregistered = resolve; }) });
  const calls = ["/api/modules/", "/api/sidebar/"].map((path) => assert.rejects(proxyAuth.withProxyAuth(path), proxyAuth.ProxyLoginRequiredError));
  await settle();
  window.dispatchEvent(new Event("input"));
  unregistered(true);
  await Promise.all(calls);
  assert.deepEqual(page.steps, []);
  assert.ok(page.asked > 0);
  navigator.serviceWorker.getRegistration = async () => undefined;
  await proxyAuth.startProxyLogin();
  assert.deepEqual(page.steps, ["reload"]);
});

test("does nothing when the request is aborted during the probe", async () => {
  const controller = new AbortController();
  globalThis.fetch = mock.fn((_url, init) => init.redirect !== "manual" ? Promise.reject(networkError) : new Promise((resolve, reject) => {
    init.signal?.addEventListener("abort", () => reject(init.signal.reason));
    setTimeout(() => resolve(redirected), 5);
  }));
  const call = assert.rejects(proxyAuth.withProxyAuth("/api/modules/", { signal: controller.signal }), { name: "AbortError" });
  await new Promise((resolve) => setTimeout(resolve, 1));
  controller.abort();
  await call;
  await settle();
  assert.deepEqual(page.steps, []);
  assert.equal(page.asked, 0);
});

test("does not probe an API on another origin", async () => {
  await assert.rejects(proxyAuth.withProxyAuth("https://api.example/api/modules/"), networkError);
  assert.equal(globalThis.fetch.mock.callCount(), 1);
});

test("returns a successful response without a probe", async () => {
  const response = { type: "basic", ok: true };
  globalThis.fetch = mock.fn(async () => response);
  assert.equal(await proxyAuth.withProxyAuth("/api/modules/"), response);
  assert.equal(globalThis.fetch.mock.callCount(), 1);
});

test("does not loop when the login does not help", async () => {
  void proxyAuth.withProxyAuth("/api/modules/");
  await settle();
  assert.deepEqual(page.steps, ["unregister", "reload"]);
  await openPage("/app/areas", page.storage);
  await assert.rejects(proxyAuth.withProxyAuth("/api/modules/"));
  assert.deepEqual(page.steps, []);
  assert.equal(page.asked, 1);
});

test("asks when the session storage is not available", async () => {
  window.sessionStorage.setItem = () => { throw new Error("denied"); };
  await assert.rejects(proxyAuth.withProxyAuth("/api/modules/"));
  assert.deepEqual(page.steps, []);
  assert.equal(page.asked, 1);
});

test("treats a login page on another origin as a missing session", async () => {
  // The login allows cross-origin requests, so fetch() follows the redirect and returns the page.
  globalThis.fetch = mock.fn(async () => ({ ok: true, redirected: true, url: "https://login.example/auth" }));
  window.dispatchEvent(new Event("input"));
  await assert.rejects(proxyAuth.withProxyAuth("/api/modules/"));
  assert.equal(page.asked, 1);
  assert.equal(globalThis.fetch.mock.callCount(), 1);
});

test("returns a response redirected within the app", async () => {
  const response = { ok: true, redirected: true, url: `${ORIGIN}/api/modules/` };
  globalThis.fetch = mock.fn(async () => response);
  assert.equal(await proxyAuth.withProxyAuth("/api/modules"), response);
});

test("reloads without a service worker, for example over plain HTTP", async () => {
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: {} });
  await proxyAuth.startProxyLogin();
  assert.deepEqual(page.steps, ["reload"]);
});

test("reloads when unregistering the service worker fails", async () => {
  navigator.serviceWorker.getRegistration = async () => { throw new Error("denied"); };
  await proxyAuth.startProxyLogin();
  assert.deepEqual(page.steps, ["reload"]);
});
