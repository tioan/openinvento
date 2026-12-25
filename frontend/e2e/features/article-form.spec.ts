import { expect, test, type Page } from '@playwright/test'
import { t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { picture } from './helpers.ts'

let fixtures: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test.afterEach(() => fixtures.remove())

type Stored = { uuid: string; name: string; image: string | null }

const alerts = (page: Page) => page.getByRole('main').getByRole('alert')
const photoField = (page: Page) => page.locator('main form input[type=file]').first()

/** A large photo takes a while to scale down. */
const slowDownPhotos = (page: Page) => page.evaluate(() => {
  const toBlob = HTMLCanvasElement.prototype.toBlob
  HTMLCanvasElement.prototype.toBlob = function (...options) { setTimeout(() => toBlob.apply(this, options), 1500) }
})

async function openNewArticle(page: Page) {
  await page.goto('/app/articles/new')
  await expect(page.locator('input[name=name]')).toBeVisible()
  await page.waitForLoadState('networkidle')
}

test('a new article saved right after choosing a photo keeps it', async ({ page }) => {
  const name = `Photo at once ${Date.now()}`
  await openNewArticle(page)
  await page.locator('input[name=name]').fill(name)
  const save = page.locator('button[form=article-create-form]')

  // A photo that can't be read doesn't keep the article from being saved.
  await photoField(page).setInputFiles({ name: 'broken.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('no photo') })
  await expect(page.locator('[data-save-bar]').getByRole('alert')).toBeVisible()
  await expect(save).toBeEnabled()

  const photo = await picture(page, 'new.jpg', 'green')
  await slowDownPhotos(page)
  await photoField(page).setInputFiles(photo)
  await save.click()
  await expect(page).toHaveURL(/\/app\/areas$/)
  const entries: Stored[] = await call(page, 'GET', `/api/entries/?inventory=${fixtures.inventory}&type=article`)
  const stored = entries.find((entry) => entry.name === name)!
  await call(page, 'DELETE', `/api/entries/${stored.uuid}/`)
  expect(stored.image).toBeTruthy()
})

test('an article saved right after choosing a photo keeps it', async ({ page }) => {
  const uuid = await fixtures.entry(`Photo later ${Date.now()}`)
  await page.goto(`/app/articles/${uuid}`)
  await expect(page.locator('input[name=name]')).toBeVisible()
  await page.waitForLoadState('networkidle')
  const photo = await picture(page, 'later.jpg', 'blue')
  await slowDownPhotos(page)
  await photoField(page).setInputFiles(photo)
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas$/)
  const stored: Stored = await call(page, 'GET', `/api/entries/${uuid}/`)
  expect(stored.image).toBeTruthy()
})

const assistantSettings = /\/api\/ai_assistant\/inventories\/[^/]+\/settings\/$/

test('the form for a new article shows no error when the AI assistant is off', async ({ page }) => {
  const { enabled_modules: enabled } = await call(page, 'GET', '/api/instance-settings/')
  expect(enabled).not.toContain('ai_assistant')
  await openNewArticle(page)
  await expect(alerts(page)).toHaveCount(0)
})

test('the form for a new article shows an error of the AI assistant', async ({ page }) => {
  await page.route(assistantSettings, (route) => route.fulfill({ status: 500, json: { detail: 'The settings are damaged.' } }))
  await openNewArticle(page)
  await expect(alerts(page)).toHaveText('The settings are damaged.')
  await expect(page.getByRole('button', { name: t('aiQuickCreation.open') })).toHaveCount(0)
})
