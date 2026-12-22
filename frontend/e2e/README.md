# UI tests

[Playwright](https://playwright.dev) opens the built frontend in a browser and uses it like a person. Each run
starts its own backend with an empty database on a free port, fills it with
`backend/scripts/seed_test_data.py` and deletes it at the end.

Install the dependencies of the backend (a virtual environment in `backend/.venv`, or name an interpreter with
`PYTHON`), and once the browser. Then, in `frontend/`:

```sh
pnpm exec playwright install --only-shell chromium
pnpm run test:e2e
```

After a failure, `pnpm exec playwright show-trace test-results/<test>/trace.zip` shows every step.
`E2E_DEBUG=1` prints the log of the backend.

## Writing tests

- Cover main paths. Rules and edge cases belong in the backend tests.
- Don't look for translated texts. Use names of sample data, form fields, ids and addresses.
  `E2E_LOCALE=de-DE pnpm run test:e2e` runs the tests in another language.
- Don't wait for a fixed time. `await expect(…)` waits until the page is ready.

## Local additions (branch test/frontend-ui-features, not for upstream)

`e2e/check.sh <checkout>` tests another checkout, for example the worktree of a branch before its PR. Several can run
at the same time. `e2e/check.sh <checkout> e2e/articles` runs one file, `E2E_LOCALE=de-DE e2e/check.sh …` another
language.

- `features/`: main paths of prepared branches. A test skips itself when the checkout doesn't have the feature.
- `features/known-issues.spec.ts`: bugs that are not fixed yet. They are marked with `test.fail()` and turn red when
  the bug is gone. Then move the test to where it belongs.
