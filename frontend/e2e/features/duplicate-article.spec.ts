import { expect, test, type Page } from '@playwright/test'
import { hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { addPhotos, answerQuestions, button, entryAction, expectFitsOnPhone, fieldInput, look, photoSection } from './helpers.ts'

test.skip(!hasText('articles.page.duplicate'), 'articles can not be duplicated')

let fixtures: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test.afterEach(() => fixtures.remove())

const heading = (page: Page, name: string) => page.getByRole('heading', { name, exact: true, level: 1 })
const copyHint = (page: Page) => page.getByRole('status').filter({ hasText: t('articles.page.copyHint') })

async function openArticle(page: Page, uuid: string, name: string) {
  await page.goto(`/app/articles/${uuid}`)
  await expect(heading(page, name)).toBeVisible()
  await page.waitForLoadState('networkidle')
}

/** Duplicate the open article and return the ID of the copy. With further photos, the dialog offers them. */
async function duplicate(page: Page, name: string, photos?: 'with' | 'without') {
  const original = page.url()
  await button(page, 'articles.page.duplicate').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.locator('input[name=count]')).toHaveValue('1')
  await expect(dialog.locator('input[name=name]')).toHaveValue(t('articles.page.copyName', { name }))
  const further = dialog.locator('input[name=photos]')
  if (photos) {
    await expect(further).not.toBeChecked()
    if (photos === 'with') await further.check()
    await look(page, `duplicate-article-photos-${photos}`)
  }
  await expect(dialog.locator('button[type=submit]')).toBeEnabled()
  if (!photos) await expect(further).toHaveCount(0)
  await dialog.locator('button[type=submit]').click()
  await expect(heading(page, t('articles.page.copyName', { name }))).toBeVisible()
  await expect(page).not.toHaveURL(original)
  await expect(copyHint(page)).toBeVisible()
  return new URL(page.url()).pathname.split('/').pop()!
}

test('duplicate an article, change the copy and save it', async ({ page }) => {
  const name = `Clamp ${Date.now()}`
  const uuid = await fixtures.entry(name, { quantity: 3, icon: 'Hammer', description: 'Blue', manufacturer: 'ACME' })
  await call(page, 'POST', `/api/entries/${uuid}/pieces/`, { pieces: [{ serial_number: `SN-${name}` }] })
  await openArticle(page, uuid, name)
  await addPhotos(page, ['red'])
  await look(page, 'duplicate-article')

  const copy = await duplicate(page, name, 'without')
  await expect(page.locator('input[name=quantity]')).toHaveValue('3')
  await expect(page.locator('textarea[name=description], input[name=description]')).toHaveValue('Blue')
  await expect(fieldInput(page, 'manufacturer')).toHaveValue('ACME')
  // What belongs to the one piece stays with the original.
  await expect(photoSection(page).getByRole('listitem')).toHaveCount(0)
  await expect(page.getByText(`SN-${name}`)).toHaveCount(0)
  await look(page, 'duplicate-article-copy')
  await expectFitsOnPhone(page)

  const changed = `Bigger ${name}`
  await page.locator('input[name=name]').fill(changed)
  await page.locator('button[form=article-details-form]').click()
  await expect(page).toHaveURL(/\/app\/areas$/)
  const [original, stored] = [await call(page, 'GET', `/api/entries/${uuid}/`), await call(page, 'GET', `/api/entries/${copy}/`)]
  expect([original.name, stored.name, stored.icon]).toEqual([name, changed, 'Hammer'])
  expect(stored.identifier).not.toBe(original.identifier)
  await call(page, 'DELETE', `/api/entries/${copy}/`)
})

test('the copy gets the further photos on request', async ({ page }) => {
  const name = `Lamp ${Date.now()}`
  const uuid = await fixtures.entry(name)
  await openArticle(page, uuid, name)
  await addPhotos(page, ['red', 'blue'])

  // Cancel the question: nothing happens.
  await button(page, 'articles.page.duplicate').click()
  await page.getByRole('dialog').getByRole('button', { name: t('actions.cancel') }).first().click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page).toHaveURL(new RegExp(uuid))

  const copy = await duplicate(page, name, 'with')
  await expect(photoSection(page).getByRole('listitem')).toHaveCount(2)
  await expectFitsOnPhone(page)
  await call(page, 'DELETE', `/api/entries/${copy}/`)
  // The photos of the original are files of their own.
  await openArticle(page, uuid, name)
  await expect(photoSection(page).getByRole('listitem')).toHaveCount(2)
  await expect.poll(() => photoSection(page).locator('img').evaluateAll((images: HTMLImageElement[]) => images.every((image) => image.naturalWidth > 0))).toBe(true)
})

test('deleting the copy leads back to the original', async ({ page }) => {
  const name = `Vise ${Date.now()}`
  const uuid = await fixtures.entry(name)
  await openArticle(page, uuid, name)
  const copy = await duplicate(page, name)
  await answerQuestions(page)
  await button(page, 'articles.page.deleteCopy').click()
  await expect(page).toHaveURL(new RegExp(uuid))
  await expect(heading(page, name)).toBeVisible()
  await expect(copyHint(page)).toHaveCount(0)
  await expect(entryAction(page, 'navActions.delete')).toBeVisible()
  expect((await page.request.get(`/api/entries/${copy}/`)).status()).toBe(404)
})

test('unsaved changes have to be saved before', async ({ page }) => {
  const name = `Rasp ${Date.now()}`
  const uuid = await fixtures.entry(name)
  await openArticle(page, uuid, name)
  await page.locator('input[name=quantity]').fill('7')
  await button(page, 'articles.page.duplicate').click()
  await expect(page.locator('[data-save-bar]').getByRole('alert')).toHaveText(t('articles.page.errors.unsavedChanges'))
  await expect(page).toHaveURL(new RegExp(uuid))
  await expect(page.locator('input[name=quantity]')).toHaveValue('7')
})
