import { createServer, type AddressInfo } from 'node:net'
import { defineConfig, devices } from '@playwright/test'
import { sessionFile } from './e2e/support.ts'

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

const backendURL = `http://127.0.0.1:${process.env.E2E_BACKEND_PORT}`
const baseURL = `http://localhost:${process.env.E2E_FRONTEND_PORT}`

export default defineConfig({
  testDir: './e2e',
  // All tests share one backend and one account.
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  reporter: 'list',
  use: {
    baseURL,
    locale: process.env.E2E_LOCALE ?? 'en-US',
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
      url: `${backendURL}/api/health`,
      env: { E2E_BASE_URL: baseURL },
      gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 },
      stdout: 'ignore',
      stderr: process.env.E2E_DEBUG ? 'pipe' : 'ignore',
    },
    {
      command: `pnpm exec vite build && pnpm exec vite preview --port ${process.env.E2E_FRONTEND_PORT} --strictPort`,
      url: baseURL,
      env: { VITE_BACKEND_ORIGIN: backendURL },
      timeout: 120_000,
    },
  ],
})
