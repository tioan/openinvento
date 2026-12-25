import { expect, test } from '@playwright/test'
import { t } from '../support.ts'
import { call, selectedInventory } from './api.ts'

const key = (name: string) => t(`settings.inventory.providers.${name}`)
const text = (name: string, values = {}) => t(`quickActions.magicImportPage.${name}`, values)
const photo = {
  name: 'bench.png', mimeType: 'image/png',
  buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64'),
}

// Also after a failure, so that the next test starts without a provider.
test.afterEach(async ({ page }) => {
  await page.unrouteAll()
  const { uuid } = await selectedInventory(page)
  const providers = await call(page, 'GET', `/api/third-party-providers/?inventory=${uuid}`)
  for (const provider of providers.results ?? providers) await call(page, 'DELETE', `/api/third-party-providers/${provider.uuid}/`)
})

test('an administrator adds a provider and removes it', async ({ page }) => {
  await page.goto('/app/inventory-settings/providers')
  const section = page.locator('#third-party-providers')
  await section.getByLabel(key('nameLabel')).fill('Bench provider')
  await expect(section.getByRole('button', { name: key('addProvider') })).toBeDisabled()
  await section.getByLabel(key('keyLabel')).fill('not-a-real-key')
  await section.getByRole('button', { name: key('addProvider') }).click()

  await expect(section.getByText('Bench provider')).toBeVisible()
  await expect(section.getByText(key('keySaved'))).toBeVisible()
  await expect(section.getByLabel(key('keyLabel'))).toHaveValue('')
  await page.reload()
  await expect(section.getByText('Bench provider')).toBeVisible()
  await expect(page.getByText('not-a-real-key')).toHaveCount(0)
  await section.getByRole('button', { name: key('remove') }).click()
  await expect(section.getByText('Bench provider')).toHaveCount(0)
})

test('a photo becomes articles, after a look at the suggestions', async ({ page }) => {
  await page.goto('/app/dashboard')
  const { uuid: inventory } = await selectedInventory(page)
  await call(page, 'POST', '/api/third-party-providers/', {
    inventory, provider: 'gemini', type: 'object_detection_llm', name: 'Bench provider', api_key: 'not-a-real-key',
  })
  // The answer of the backend. How it comes from a provider is in the tests of the backend.
  await page.route('**/api/entries/magic-import/', (route) => route.fulfill({ json: { articles: [
    { name: 'Bench vise', description: 'Blue', quantity: 1, icon: null },
    { name: 'Shadow', description: '', quantity: 1, icon: null },
  ] } }))
  const made: string[] = []
  page.on('response', async (response) => {
    if (response.request().method() === 'POST' && response.status() === 201) made.push((await response.json()).uuid)
  })
  try {
    await page.goto('/app/magic-article-import')
    // The only provider is chosen already.
    await expect(page.locator('#magic-provider')).toHaveValue('Bench provider')
    await page.locator('main input[type=file]').last().setInputFiles(photo)
    await page.getByRole('button', { name: text('identifyItems') }).click()

    const drafts = page.getByRole('main').getByRole('article')
    await expect(drafts).toHaveCount(2)
    await drafts.nth(1).getByRole('button', { name: text('removeItem', { count: 2 }) }).click()
    await expect(drafts).toHaveCount(1)
    await drafts.getByLabel(text('name')).fill('Small bench vise')
    await drafts.getByLabel(text('quantity')).fill('3')
    await page.getByRole('button', { name: text('createArticles', { count: 1 }) }).click()

    await expect(page).toHaveURL(/\/app\/dashboard$/)
    await expect.poll(() => made.length).toBe(1)
    expect(await call(page, 'GET', `/api/entries/${made[0]}/`)).toMatchObject({ name: 'Small bench vise', description: 'Blue', quantity: 3 })
  } finally {
    for (const uuid of made) await call(page, 'DELETE', `/api/entries/${uuid}/`)
  }
})
