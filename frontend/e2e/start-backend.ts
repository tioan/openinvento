// Starts a backend with an empty database in a temporary folder and deletes the folder at the end.
import { execFileSync, spawn } from 'node:child_process'
import { cpSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { admin, backendDirectory, incompatibleModule, python } from './support.ts'

const dataDirectory = mkdtempSync(path.join(tmpdir(), 'openinvento-e2e-'))
process.on('exit', () => rmSync(dataDirectory, { recursive: true, force: true }))

const hasModule = (file: string) => existsSync(path.join(backendDirectory, 'modules', file))

/** A copy of the backend with one more module that doesn't fit, so the tested checkout stays as it is. */
function copyWithIncompatibleModule() {
  const copy = path.join(dataDirectory, 'backend')
  cpSync(backendDirectory, copy, {
    recursive: true,
    filter: (source) => !['.venv', 'data', 'build', '__pycache__'].includes(path.basename(source)),
  })
  const folder = path.join(copy, 'modules', incompatibleModule.id)
  mkdirSync(folder)
  writeFileSync(path.join(folder, '__init__.py'), '')
  writeFileSync(path.join(folder, 'apps.py'), "raise RuntimeError('The code of a module that does not fit was loaded')\n")
  writeFileSync(path.join(folder, 'module.json'), JSON.stringify({
    name: incompatibleModule.name, description: 'Only for the UI tests.', uses: ['page'], api: 1, requires: [incompatibleModule.requires],
  }))
  return copy
}

const options = {
  cwd: hasModule('contract.py') ? copyWithIncompatibleModule() : backendDirectory,
  stdio: 'inherit' as const,
  env: {
    ...process.env,
    SECRET_KEY: 'only-for-the-ui-tests',
    DATA_DIRECTORY: dataDirectory,
    DATABASE_PATH: path.join(dataDirectory, 'db.sqlite3'),
    CACHE_DIR: path.join(dataDirectory, 'cache'),
    APP_URL: process.env.E2E_BASE_URL,
    // All modules of the tested checkout that the tests in features/ use.
    OPENINVENTO_MODULES: ['loans', 'collections', 'sales', 'purchases', 'publicpage', 'stocktake'].filter((name) => existsSync(path.join(backendDirectory, 'modules', name, 'module.json'))).join(','),
    CREATE_INIT_ADMIN: 'true',
    INIT_ADMIN_USERNAME: admin.username,
    INIT_ADMIN_PASSWORD: admin.initialPassword,
    // Only the receivers of the tests on this machine can be reached.
    NOTIFICATIONS_ALLOWED_NETWORKS: '127.0.0.0/8',
    EMAIL_HOST: '127.0.0.1',
    EMAIL_PORT: process.env.E2E_SMTP_PORT,
    EMAIL_FROM: 'openinvento@example.org',
    ENABLE_UPDATE_CHECKER: 'false',
    // The tests send more requests per minute than a person.
    DRF_ANON_RATE: '10000/minute',
    DRF_USER_RATE: '10000/minute',
    DRF_AUTH_RATE: '10000/minute',
  },
}

execFileSync(python, ['manage.py', 'migrate'], options)
execFileSync(python, ['manage.py', 'create_initial_admin'], options)

const server = spawn(python, ['manage.py', 'runserver', `127.0.0.1:${process.env.E2E_BACKEND_PORT}`, '--noreload'], options)
// Sends what is in the outbox of the notifications.
const scheduler = hasModule('notifications') ? spawn(python, ['manage.py', 'run_daily_scheduler'], options) : null
server.on('exit', (code) => { scheduler?.kill(); process.exit(code ?? 0) })
for (const signal of ['SIGTERM', 'SIGINT'] as const) process.on(signal, () => server.kill(signal))
