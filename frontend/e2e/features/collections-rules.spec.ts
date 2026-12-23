import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, createCollection, expectFitsOnPhone, openAsVisitor, publish } from './helpers.ts'

test.skip(!has('modules/collections/RuleSection.tsx'), 'no rule for collections')

/** Requests with the session of the page. */
async function api(page: Page, method: string, path: string, data?: unknown) {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const response = await page.request.fetch(path, { method, data, headers: { 'X-CSRFToken': token } })
  expect(response.ok(), `${method} ${path}: ${response.status()}`).toBe(true)
  return response.json()
}

test('entries come in through a tag and leave with it', async ({ page, browser }) => {
  page.on('dialog', (dialog) => void dialog.accept())
  await createCollection(page, 'Things for trips', [])
  const address = page.url()
  const collection = await api(page, 'GET', `/api/collections/${address.split('/').pop()}/`)
  const tag = await api(page, 'POST', '/api/tags/', { inventory: collection.inventory, name: 'Trips', color: '#16a34a' })
  const articles: { uuid: string; name: string }[] = await api(page, 'GET', `/api/entries/?inventory=${collection.inventory}&type=article`)
  const setTags = (name: string, tags: string[]) =>
    api(page, 'PATCH', `/api/entries/${articles.find((article) => article.name === name)?.uuid}/`, { tags })
  await setTags('Bicycle pump', [tag.uuid])
  await page.reload()
  const link = await publish(page)

  await button(page, 'collections.edit').click()
  await page.getByRole('button', { name: t('inventoryTags.editTags') }).click()
  await page.getByRole('button', { name: 'Trips', exact: true }).click()
  await page.keyboard.press('Escape')
  await button(page, 'collections.save').click()
  const main = page.getByRole('main')
  await expect(page.getByTestId('collection-rule')).toContainText('Trips')
  await expect(main.getByRole('link', { name: 'Bicycle pump' })).toContainText(t('collections.rule.through', { tags: 'Trips' }))
  await expect(page.getByRole('button', { name: t('collections.removeEntry', { name: 'Bicycle pump' }) })).toHaveCount(0)
  await expectFitsOnPhone(page)

  // The card of the article shows it as a fixed part of the collection.
  await main.getByRole('link', { name: 'Bicycle pump' }).click()
  const box = page.getByRole('checkbox', { name: /Things for trips/ })
  await expect(box).toBeChecked()
  await expect(box).toBeDisabled()

  // Where only the owner edits, a new entry stays hidden until the owner shows it.
  await api(page, 'PATCH', `/api/collections/${collection.uuid}/`, { edit_mode: 'owner' })
  await setTags('Drill bit set', [tag.uuid])
  const visitor = await openAsVisitor(browser, link)
  await expect(visitor.getByText('Bicycle pump')).toBeVisible()
  await expect(visitor.getByText('Drill bit set')).toHaveCount(0)
  await page.goto(address)
  await page.getByRole('button', { name: t('collections.public.show', { name: 'Drill bit set' }) }).click()
  await expect(page.getByRole('button', { name: t('collections.public.hide', { name: 'Drill bit set' }) })).toBeVisible()
  await visitor.reload()
  await expect(visitor.getByText('Drill bit set')).toBeVisible()

  await setTags('Drill bit set', [])
  await setTags('Bicycle pump', [])
  await visitor.reload()
  await expect(visitor.getByText('Drill bit set')).toHaveCount(0)
  await expect(visitor.getByText('Bicycle pump')).toHaveCount(0)
})
