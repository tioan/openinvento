// Starts a backend with an empty database in a temporary folder and deletes the folder at the end.
import { execFileSync, spawn } from 'node:child_process'
import { existsSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { admin, backendDirectory, python } from './support.ts'

const dataDirectory = mkdtempSync(path.join(tmpdir(), 'openinvento-e2e-'))
process.on('exit', () => rmSync(dataDirectory, { recursive: true, force: true }))

const options = {
  cwd: backendDirectory,
  stdio: 'inherit' as const,
  env: {
    ...process.env,
    SECRET_KEY: 'only-for-the-ui-tests',
    DATA_DIRECTORY: dataDirectory,
    DATABASE_PATH: path.join(dataDirectory, 'db.sqlite3'),
    CACHE_DIR: path.join(dataDirectory, 'cache'),
    APP_URL: process.env.E2E_BASE_URL,
    // All modules of the tested checkout that the tests in features/ use.
    OPENINVENTO_MODULES: ['loans', 'collections', 'sales', 'purchases', 'publicpage'].filter((name) => existsSync(path.join(backendDirectory, 'modules', name, 'module.json'))).join(','),
    CREATE_INIT_ADMIN: 'true',
    INIT_ADMIN_USERNAME: admin.username,
    INIT_ADMIN_PASSWORD: admin.initialPassword,
    // The tests send more requests per minute than a person.
    DRF_ANON_RATE: '10000/minute',
    DRF_USER_RATE: '10000/minute',
    DRF_AUTH_RATE: '10000/minute',
  },
}

execFileSync(python, ['manage.py', 'migrate'], options)
execFileSync(python, ['manage.py', 'create_initial_admin'], options)

const server = spawn(python, ['manage.py', 'runserver', `127.0.0.1:${process.env.E2E_BACKEND_PORT}`, '--noreload'], options)
server.on('exit', (code) => process.exit(code ?? 0))
for (const signal of ['SIGTERM', 'SIGINT'] as const) process.on(signal, () => server.kill(signal))
