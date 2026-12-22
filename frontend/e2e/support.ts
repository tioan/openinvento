import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const backendDirectory = fileURLToPath(new URL('../../backend', import.meta.url))

// PYTHON names an interpreter that has the dependencies of the backend.
const virtualEnvironment = path.join(backendDirectory, '.venv/bin/python')
export const python = process.env.PYTHON ?? (existsSync(virtualEnvironment) ? virtualEnvironment : 'python3')

/** The administrator of the throwaway instance. The first sign-in asks for a new password. */
export const admin = {
  username: 'e2e-admin',
  initialPassword: 'first-password-of-the-ui-tests',
  password: 'second-password-of-the-ui-tests',
}

/** The session that setup.ts stores for the other tests. */
export const sessionFile = 'test-results/session.json'
