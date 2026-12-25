// Starts a backend with an empty database in a temporary folder and deletes the folder at the end.
import { execFileSync, spawn, type ChildProcess } from 'node:child_process'
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { admin, appDirectory, backendDirectory, incompatibleModule, python } from './support.ts'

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
  // Printers have fixed ports, which nobody can configure. The fake printer of the tests has others.
  for (const [file, port] of [['sending.py', process.env.E2E_PRINTER_PORT], ['snmp.py', process.env.E2E_PRINTER_STATE_PORT]]) {
    const source = path.join(copy, 'modules', 'label_printers', file ?? '')
    if (existsSync(source)) writeFileSync(source, readFileSync(source, 'utf8').replace(/^PORT = \d+$/m, `PORT = ${port}`))
  }
  const folder = path.join(copy, 'modules', incompatibleModule.id)
  mkdirSync(folder)
  writeFileSync(path.join(folder, '__init__.py'), '')
  writeFileSync(path.join(folder, 'apps.py'), "raise RuntimeError('The code of a module that does not fit was loaded')\n")
  // The version of the checkout, so that only the missing requirement is in the way. Older checkouts have no contract.
  const contract = path.join(copy, 'modules/contract.py')
  const apiVersion = existsSync(contract) ? Number(/^API_VERSION = (\d+)/m.exec(readFileSync(contract, 'utf8'))?.[1]) : 1
  writeFileSync(path.join(folder, 'module.json'), JSON.stringify({
    name: incompatibleModule.name, description: 'Only for the UI tests.', uses: ['page'], api: apiVersion, requires: [incompatibleModule.requires],
  }))
  return copy
}

let catalogKeys: Record<string, string> = {}

/** Builds and signs the modules of the catalog tests, and returns the variables that make the backend use them. */
function buildCatalog(folder: string) {
  const script = fileURLToPath(new URL('build-catalog.py', import.meta.url))
  const keys = execFileSync(python, [script, appDirectory, folder], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }).trim().split(',')
  catalogKeys = { 'keys-first': keys[0], 'keys-both': keys.join(','), 'keys-second': keys[1] }
  return { MODULE_CATALOG_URL: `http://127.0.0.1:${process.env.E2E_CATALOG_PORT}/index.json`, MODULE_CATALOG_KEYS: keys[0] }
}
const catalogDirectory = path.join(dataDirectory, 'catalog')
const catalog: Record<string, string> = hasModule('catalog.py') ? buildCatalog(catalogDirectory) : {}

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
    OPENINVENTO_MODULES: ['loans', 'collections', 'sales', 'purchases', 'publicpage', 'stocktake', 'reports'].filter((name) => existsSync(path.join(backendDirectory, 'modules', name, 'module.json'))).join(','),
    CREATE_INIT_ADMIN: 'true',
    ENABLE_SIGNUP: 'true',
    INIT_ADMIN_USERNAME: admin.username,
    INIT_ADMIN_PASSWORD: admin.initialPassword,
    // Only the receivers of the tests on this machine can be reached.
    NOTIFICATIONS_ALLOWED_NETWORKS: '127.0.0.0/8',
    LABEL_PRINTERS_ALLOWED_NETWORKS: '127.0.0.0/8',
    EMAIL_HOST: '127.0.0.1',
    EMAIL_PORT: process.env.E2E_SMTP_PORT,
    EMAIL_FROM: 'openinvento@example.org',
    ENABLE_UPDATE_CHECKER: 'false',
    ...catalog,
    // The tests send more requests per minute than a person.
    DRF_ANON_RATE: '10000/minute',
    DRF_USER_RATE: '10000/minute',
    DRF_AUTH_RATE: '10000/minute',
  } as NodeJS.ProcessEnv,
}

execFileSync(python, ['manage.py', 'migrate'], options)
execFileSync(python, ['manage.py', 'create_initial_admin'], options)

let server: ChildProcess
let scheduler: ChildProcess | null
let restarting = false
let starts = 0

/** What docker/entrypoint.sh does after the signal USR2. */
function restart() {
  restarting = true
  server.kill('SIGTERM')
}

function start() {
  starts += 1
  const env = { ...options.env, ENTRYPOINT_PID: String(process.pid), ENTRYPOINT_START: String(starts) }
  server = spawn(python, ['manage.py', 'runserver', `127.0.0.1:${process.env.E2E_BACKEND_PORT}`, '--noreload'], { ...options, env })
  // Sends what is in the outbox of the notifications.
  scheduler = hasModule('notifications') ? spawn(python, ['manage.py', 'run_daily_scheduler'], options) : null
  server.on('exit', (code) => {
    scheduler?.kill()
    if (!restarting) process.exit(code ?? 0)
    restarting = false
    execFileSync(python, ['manage.py', 'migrate'], options)
    start()
  })
}
start()
process.on('SIGUSR2', restart)
for (const signal of ['SIGTERM', 'SIGINT'] as const) process.on(signal, () => { restarting = false; server.kill(signal) })

if (hasModule('catalog.py')) {
  let index = 'index-1.json'
  createServer((request, response) => {
    const file = path.basename(request.url ?? '')
    if (request.method === 'POST') {
      // POST /index-2.json for the next state of the catalog. The others are what an administrator does on the server:
      // start it with other keys, or lose the files of the modules, as after restoring a backup.
      if (file in catalogKeys) {
        options.env.MODULE_CATALOG_KEYS = catalogKeys[file]
        restart()
      } else if (file === 'lose-files') {
        rmSync(path.join(dataDirectory, 'modules', 'example_notes'), { recursive: true })
        restart()
      } else {
        index = file
      }
      response.end()
      return
    }
    const target = path.join(catalogDirectory, file === 'index.json' ? index : file)
    if (!existsSync(target)) { response.writeHead(404).end(); return }
    response.end(readFileSync(target))
  }).listen(Number(process.env.E2E_CATALOG_PORT), '127.0.0.1')
}
