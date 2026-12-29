// The questions behind the confirm dialog of the app: their order, who gets which answer, and a page without the dialog.
import assert from "node:assert/strict";
import { after, before, beforeEach, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const root = fileURLToPath(new URL("..", import.meta.url));
let server;
let confirm;
let asked;
let stop;

before(async () => {
  // Vite reads the TypeScript source. Nothing is built or served.
  server = await createServer({
    configFile: false,
    root,
    logLevel: "silent",
    appType: "custom",
    server: { middlewareMode: true, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  confirm = await server.ssrLoadModule("/src/components/confirm/confirm.ts");
});

beforeEach(() => {
  asked = [];
  globalThis.window = { confirm: (message) => { asked.push(message); return true; } };
  stop?.();
  stop = undefined;
});

after(async () => {
  stop?.();
  await server.close();
});

const question = (title) => ({ title, action: "Delete" });

test("without the dialog on the page the browser asks, with every part of the question", async () => {
  const confirmed = await confirm.askConfirm({
    title: "Delete anyway?",
    text: ["Some of this is still in use:"],
    items: ["Lent out: Drill", "Reserved: Camera bag"],
    note: "The loans are gone as well.",
    action: "Delete",
  });

  assert.equal(confirmed, true);
  assert.deepEqual(asked, ["Delete anyway?\nSome of this is still in use:\n- Lent out: Drill\n- Reserved: Camera bag\nThe loans are gone as well."]);
  assert.equal(confirm.currentQuestion(), null);
});

test("questions are shown one after the other and each caller gets its own answer", async () => {
  let changes = 0;
  stop = confirm.subscribeToQuestions(() => { changes += 1; });

  const first = confirm.askConfirm(question("Delete kit?"));
  const second = confirm.askConfirm(question("Delete checklist?"));
  const shown = confirm.currentQuestion();
  assert.equal(shown.question.title, "Delete kit?");
  // The same object until the question changes, or React would draw the dialog again and again.
  assert.equal(confirm.currentQuestion(), shown);
  assert.equal(changes, 2);

  confirm.answerQuestion(shown.id, false);
  assert.equal(await first, false);
  const next = confirm.currentQuestion();
  assert.equal(next.question.title, "Delete checklist?");

  confirm.answerQuestion(next.id, true);
  assert.equal(await second, true);
  assert.equal(confirm.currentQuestion(), null);
  assert.deepEqual(asked, []);
});

test("an answer to a question that is not on screen changes nothing", async () => {
  stop = confirm.subscribeToQuestions(() => {});
  const answer = confirm.askConfirm(question("Delete kit?"));
  const shown = confirm.currentQuestion();

  confirm.answerQuestion(shown.id + 1, true);
  assert.equal(confirm.currentQuestion(), shown);

  confirm.answerQuestion(shown.id, true);
  // A second click on the same button must not answer the next question.
  const following = confirm.askConfirm(question("Delete checklist?"));
  confirm.answerQuestion(shown.id, true);
  assert.equal(await answer, true);
  assert.equal(confirm.currentQuestion().question.title, "Delete checklist?");

  confirm.answerQuestion(confirm.currentQuestion().id, false);
  assert.equal(await following, false);
});

test("open questions count as cancelled when the dialog leaves the page", async () => {
  stop = confirm.subscribeToQuestions(() => {});
  const answer = confirm.askConfirm(question("Delete kit?"));

  stop();
  stop = undefined;

  assert.equal(await answer, false);
  assert.equal(confirm.currentQuestion(), null);
});
