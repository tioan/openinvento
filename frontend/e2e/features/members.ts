import { expect, type Browser, type Page } from '@playwright/test'
import { locale } from '../support.ts'
import { call, selectedInventory } from './api.ts'

export type Role = 'viewer' | 'borrower' | 'editor' | 'admin'

const password = 'a-password-only-for-the-ui-tests'

/** A new account in the inventory that is open. Without roles for members, the server ignores the role. */
export async function addMember(page: Page, name: string, role: Role = 'admin'): Promise<string> {
  const { uuid } = await call(page, 'POST', '/api/users/', { username: name, name, email: `${name}@example.org`, password })
  await call(page, 'POST', `/api/inventories/${(await selectedInventory(page)).uuid}/members/`, { user_uuid: uuid, role })
  return uuid
}

/** Sign in with an account of addMember(), in an own window with the width of a phone. */
export async function signInAs(browser: Browser, name: string) {
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 390, height: 844 }, locale })
  const member = await context.newPage()
  await member.goto('/')
  await member.locator('#identifier').fill(name)
  await member.locator('#password').fill(password)
  await member.locator('button[type=submit]').click()
  await expect(member).toHaveURL(/\/app\/dashboard$|\/auth\/reset$/)
  if (member.url().endsWith('/auth/reset')) {
    await member.locator('#new-password').fill(`${password}-2`)
    await member.locator('#confirm-password').fill(`${password}-2`)
    await member.locator('button[type=submit]').click()
    await expect(member).toHaveURL(/\/app\/dashboard$/)
  }
  return member
}

/** Another member of the same inventory, in an own window. */
export async function openAsMember(browser: Browser, page: Page, name: string, role: Role = 'admin') {
  await addMember(page, name, role)
  return signInAs(browser, name)
}
