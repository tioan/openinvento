import { expect, test } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, collectionSettings, createCollection, expectFitsOnPhone, publish } from './helpers.ts'

test.skip(!has('modules/collections/CollectionOwnersPage.tsx'), 'no page to assign owners')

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
})
