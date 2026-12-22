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
