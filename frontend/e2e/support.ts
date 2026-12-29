import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// E2E_APP_DIR names another checkout of OpenInvento to test, for example the worktree of a branch.
export const appDirectory = process.env.E2E_APP_DIR ?? fileURLToPath(new URL('../..', import.meta.url))
export const backendDirectory = path.join(appDirectory, 'backend')
export const frontendDirectory = path.join(appDirectory, 'frontend')

/** One folder for each checkout, so several can be tested at the same time. */
export const outputDirectory = path.join('test-results', path.basename(appDirectory))

// PYTHON names an interpreter that has the dependencies of the backend.
const virtualEnvironment = path.join(backendDirectory, '.venv/bin/python')
export const python = process.env.PYTHON ?? (existsSync(virtualEnvironment) ? virtualEnvironment : 'python3')

/** The administrator of the throwaway instance. The first sign-in asks for a new password. */
export const admin = {
  username: 'e2e-admin',
  initialPassword: 'first-password-of-the-ui-tests',
  password: 'second-password-of-the-ui-tests',
}

/** A module that start-backend.ts adds. It needs something that no version of OpenInvento has. */
export const incompatibleModule = { id: 'e2e_from_the_future', name: 'From the future', requires: 'time-travel' }

/** The session that setup.ts stores for the other tests. */
export const sessionFile = path.join(outputDirectory, 'session.json')

/** Whether the tested checkout has this file of the frontend. Tests of a feature are skipped without it. */
export const has = (file: string) => existsSync(path.join(frontendDirectory, file))

/** Whether this file of the tested frontend contains a text. For a change that adds no file and no text of the app. */
export const uses = (file: string, text: string) => has(file) && readFileSync(path.join(frontendDirectory, file), 'utf8').includes(text)

export const locale = process.env.E2E_LOCALE ?? 'en-US'
const texts = JSON.parse(readFileSync(path.join(frontendDirectory, `src/locales/${locale.slice(0, 2)}.json`), 'utf8'))

const find = (key: string) =>
  key.split('.').reduce<unknown>((part, name) => (part as Record<string, unknown> | undefined)?.[name], texts)
export const hasText = (key: string) => typeof find(key) === 'string'

/** The text of a translation key in the language of the run, for elements without another stable name. */
export function t(key: string, values: Record<string, string | number> = {}): string {
  const text = find(key)
  if (typeof text !== 'string') throw new Error(`No text for ${key} in ${locale}`)
  return text.replace(/\{\{\s*(\w+)\s*\}\}/g, (_, name: string) => String(values[name]))
}

/** A day as the date fields expect it, counted from today in local time like the pages do. */
export function day(offset: number): string {
  const date = new Date()
  date.setDate(date.getDate() + offset)
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map((part) => String(part).padStart(2, '0')).join('-')
}
