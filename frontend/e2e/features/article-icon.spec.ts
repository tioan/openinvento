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

const picker = (page: Page) => page.locator('#article-details-form button[aria-expanded]').filter({ hasText: t('articleIconPicker.choose') })
const storedIcon = async (page: Page, uuid: string) => (await call(page, 'GET', `/api/entries/${uuid}/`)).icon

async function openArticle(page: Page, uuid: string) {
  await page.goto(`/app/articles/${uuid}`)
  await expect(page.locator('input[name=name]')).toBeVisible()
  await page.waitForLoadState('networkidle')
}

async function save(page: Page) {
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas$/)
}

test('renaming an article keeps its icon', async ({ page }) => {
  const uuid = await fixtures.entry(`Icon kept ${Date.now()}`, { icon: 'Hammer' })
  await openArticle(page, uuid)
  await expect.soft(picker(page)).toContainText('Hammer')
  await page.locator('input[name=name]').fill(`Icon still kept ${Date.now()}`)
  await save(page)
  expect(await storedIcon(page, uuid)).toBe('Hammer')
})

test('an article without an icon shows the default and stays without one', async ({ page }) => {
  const uuid = await fixtures.entry(`No icon ${Date.now()}`, { icon: '' })
  await openArticle(page, uuid)
  await expect(picker(page)).toContainText('Package')
  await page.locator('input[name=quantity]').fill('4')
  await save(page)
  expect(await storedIcon(page, uuid)).toBeFalsy()
})

test('a picked icon counts as an unsaved change and is stored', async ({ page }) => {
  const uuid = await fixtures.entry(`New icon ${Date.now()}`, { icon: 'Hammer' })
  const back = page.locator('main section > a[href="/app/areas"]')

  // Without a change, the page can be left.
  await openArticle(page, uuid)
  await back.click()
  await expect(page).toHaveURL(/\/app\/areas$/)

  await openArticle(page, uuid)
  await picker(page).click()
  await page.getByRole('button', { name: 'Wrench', exact: true }).click()
  await back.click()
  await expect(page.getByText(t('articles.page.errors.unsavedChanges')).first()).toBeVisible()
  await expect(page).toHaveURL(new RegExp(uuid))
  await save(page)
  expect(await storedIcon(page, uuid)).toBe('Wrench')
})

test('an icon removed through the API stays removed', async ({ page }) => {
  const uuid = await fixtures.entry(`Icon removed ${Date.now()}`, { icon: 'Hammer' })
  await call(page, 'PATCH', `/api/entries/${uuid}/`, { icon: '' })
  await openArticle(page, uuid)
  await page.locator('input[name=quantity]').fill('2')
  await save(page)
  expect(await storedIcon(page, uuid)).toBeFalsy()
})

test('a removed image disappears at once and counts as an unsaved change', async ({ page }) => {
  const uuid = await fixtures.entry(`Image removed ${Date.now()}`)
  const storedImage = async () => (await call(page, 'GET', `/api/entries/${uuid}/`)).image
  await openArticle(page, uuid)
  await page.locator('form input[type=file]').first().setInputFiles(await picture(page, 'main.jpg', 'black'))
  await expect(page.getByText('main.jpg')).toBeVisible()
  await save(page)
  expect(await storedImage()).toBeTruthy()

  await openArticle(page, uuid)
  const remove = page.getByRole('button', { name: t('articles.page.fields.removeImage'), exact: true })
  await remove.click()
  await expect(remove).toHaveCount(0)
  await expect(page.locator('#article-details-form img')).toHaveCount(0)
  await page.locator('main section > a[href="/app/areas"]').click()
  await expect(page.getByText(t('articles.page.errors.unsavedChanges')).first()).toBeVisible()
  await expect(page).toHaveURL(new RegExp(uuid))
  await save(page)
  expect(await storedImage()).toBeFalsy()
})
