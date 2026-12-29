import { readFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test } from '@playwright/test'
import { frontendDirectory, has, t } from '../support.ts'
import { button, collectionDangerZone, collectionSettings, createCollection, expectFitsOnPhone, publish } from './helpers.ts'

test.skip(!has('modules/collections/CollectionOwnersPage.tsx'), 'no page to assign owners')

const ownership = 'modules/collections/OwnershipSection.tsx'
/** Whether the settings of a collection lead administrators of the instance to the owners page. Older checkouts reach it from the list only. */
const ownersFromSettings = has(ownership) && readFileSync(path.join(frontendDirectory, ownership), 'utf8').includes('/app/collections/owners')

test('an administrator assigns a new owner', async ({ page }) => {
  await createCollection(page, 'Left behind', [])
  const address = page.url()
  await publish(page)
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const headers = { 'X-CSRFToken': token }
  const { inventory } = await (await page.request.get(`/api/collections/${address.split('/').pop()}/`)).json()
  const created = await page.request.post('/api/users/', {
    headers, data: { username: 'new-owner', name: 'Robin New', password: 'password-of-the-new-owner', is_superuser: false },
  })
  expect(created.status()).toBe(201)
  const { uuid } = await created.json()
  const joined = await page.request.post(`/api/inventories/${inventory}/members/`, { headers, data: { user_uuid: uuid, role: 'editor' } })
  expect(joined.ok(), await joined.text()).toBe(true)

  await page.goto('/app/collections')
  await button(page, 'collections.owners.open').click()
  const row = page.getByRole('main').getByRole('listitem').filter({ hasText: 'Left behind' })
  await expect(row).toContainText(t('collections.public.badge'))
  await expectFitsOnPhone(page)
  page.on('dialog', (dialog) => void dialog.accept())
  await row.getByRole('combobox').selectOption({ label: 'Robin New' })
  await row.getByRole('button').click()
  await expect(row).toContainText(t('collections.ownedBy', { name: 'Robin New' }))
  await expect(row).not.toContainText(t('collections.public.badge'))

  await page.goto(collectionSettings(address))
  await expect(page.getByText(t('collections.ownedBy', { name: 'Robin New' }))).toBeVisible()
  await expect(button(page, 'collections.delete')).toHaveCount(0)
  if (collectionDangerZone) await expect(page.getByRole('heading', { name: t('collections.danger.title'), exact: true })).toHaveCount(0)

  // The settings of a collection name its owner, so administrators reach the owners page from there too.
  if (!ownersFromSettings) return
  await page.getByRole('main').getByRole('link', { name: t('collections.owners.open'), exact: true }).click()
  await expect(page).toHaveURL(/\/app\/collections\/owners$/)
  await expect(page.getByRole('main').getByRole('listitem').filter({ hasText: 'Left behind' })).toContainText(t('collections.ownedBy', { name: 'Robin New' }))
})
