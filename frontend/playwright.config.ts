import { createServer, type AddressInfo } from 'node:net'
import { defineConfig, devices } from '@playwright/test'
import { frontendDirectory, locale, outputDirectory, sessionFile } from './e2e/support.ts'

/** Ask the system for a free port, so the tests never reach an instance that already runs. */
function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = createServer()
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address() as AddressInfo
      server.close(() => resolve(port))
    })
  })
}

// The test processes load this file again. They inherit the environment and with it the ports.
process.env.E2E_BACKEND_PORT ??= String(await freePort())
process.env.E2E_FRONTEND_PORT ??= String(await freePort())
// The tests of notifications listen here for the emails of the backend.
process.env.E2E_SMTP_PORT ??= String(await freePort())
// start-backend.ts serves a catalog of external modules here, and restarts the backend when a test asks for it.
process.env.E2E_CATALOG_PORT ??= String(await freePort())
// The fake printer of the tests of label printers: for the labels, and for its state.
process.env.E2E_PRINTER_PORT ??= String(await freePort())
process.env.E2E_PRINTER_STATE_PORT ??= String(await freePort())

const backendURL = `http://127.0.0.1:${process.env.E2E_BACKEND_PORT}`
const baseURL = `http://localhost:${process.env.E2E_FRONTEND_PORT}`
// A new database and a build take minutes while other test runs keep the machine busy.
const startTimeout = 300_000

export default defineConfig({
  testDir: './e2e',
  outputDir: outputDirectory,
  // All tests share one backend and one account.
  workers: 1,
  timeout: 20_000,
  forbidOnly: Boolean(process.env.CI),
  reporter: 'list',
  use: {
    baseURL,
    locale,
    // The service worker of the PWA would answer requests in place of the server.
    serviceWorkers: 'block',
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'setup', testMatch: 'setup.ts' },
    {
      name: 'chromium',
      dependencies: ['setup'],
      use: { ...devices['Desktop Chrome'], storageState: sessionFile },
    },
  ],
  webServer: [
    {
      command: 'node e2e/start-backend.ts',
      cwd: import.meta.dirname,
      url: `${backendURL}/api/health`,
      env: { E2E_BASE_URL: baseURL },
      timeout: startTimeout,
      gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 },
      stdout: 'ignore',
      stderr: process.env.E2E_DEBUG ? 'pipe' : 'ignore',
    },
    {
      cwd: frontendDirectory,
      command: `node_modules/.bin/vite build && node_modules/.bin/vite preview --port ${process.env.E2E_FRONTEND_PORT} --strictPort`,
      url: baseURL,
      env: { VITE_BACKEND_ORIGIN: backendURL },
      timeout: startTimeout,
    },
  ],
})
