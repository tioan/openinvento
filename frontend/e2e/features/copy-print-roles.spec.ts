import { expect, test } from '@playwright/test'
import { has, locale, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnPhone, look } from './helpers.ts'

test.skip(!has('src/hooks/use-can.ts') || !has('src/components/inventory/codes/PrintContentsDialog.tsx'), 'no roles or no contents lists')

test('duplicating and printing the contents need the role to edit', async ({ browser, page }) => {
  await page.goto('/app/areas')
  const inventory = (await selectedInventory(page)).uuid
  const fixtures = new Fixtures(page, inventory)
  // The first inventory by name is the selected one, and a new account has one of its own.
  const [name, password] = [`member-${Date.now()}`, 'a-password-only-for-the-ui-tests']
  const area = await fixtures.entry(`Attic ${name}`, { type: 'area' })
  const shelf = await fixtures.entry(`Rack ${name}`, { type: 'shelf', parent: area })
  const box = await fixtures.entry(`Crate ${name}`, { type: 'box', parent: area })
  const article = await fixtures.entry(`Rope ${name}`, { parent: area })
  const { uuid } = await call(page, 'POST', '/api/users/', { username: name, name, email: `${name}@example.org`, password })
  await call(page, 'POST', `/api/inventories/${inventory}/members/`, { user_uuid: uuid, role: 'viewer' })

  const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 1280, height: 900 }, locale })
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

  const open = async (path: string, title: string) => {
    await member.goto(`/app/${path}`)
    await expect(member.getByRole('heading', { name: `${title} ${name}`, level: 1 })).toBeVisible()
  }
  for (const [role, count] of [['viewer', 0], ['editor', 1]] as const) {
    await call(page, 'PATCH', `/api/inventories/${inventory}/members/${uuid}/`, { role })
    await open(`areas/${area}`, 'Attic')
    await expect(button(member, 'printContents.action')).toHaveCount(count)
    await expect(button(member, 'printContents.shelf', { name: `Rack ${name}` })).toHaveCount(count)
    await open(`shelves/${shelf}`, 'Rack')
    await expect(button(member, 'printContents.action')).toHaveCount(count)
    await open(`boxes/${box}`, 'Crate')
    await expect(button(member, 'printContents.action')).toHaveCount(count)
    await open(`articles/${article}`, 'Rope')
    await expect(button(member, 'articles.page.duplicate')).toHaveCount(count)
    // Everybody may read the report.
    await member.goto('/app/reports')
    await expect(member.getByRole('main').getByRole('listitem').filter({ hasText: `Rope ${name}` })).toBeVisible()
  }

  // An Editor makes a copy, but only Admins delete.
  await open(`articles/${article}`, 'Rope')
  await button(member, 'articles.page.duplicate').click()
  await member.getByRole('dialog').locator('button[type=submit]').click()
  await expect(member.getByRole('status').filter({ hasText: t('articles.page.copyHintKeep') })).toBeVisible()
  await expect(button(member, 'articles.page.deleteCopy')).toHaveCount(0)
  await look(member, 'duplicate-article-editor')
  await expectFitsOnPhone(member)

  const copy = new URL(member.url()).pathname.split('/').pop()!
  expect(copy).not.toBe(article)
  await call(page, 'DELETE', `/api/entries/${copy}/`)
  await call(page, 'DELETE', `/api/inventories/${inventory}/members/${uuid}/`)
  await context.close()
  await fixtures.remove()
})
