import { expect, test, type Locator, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { articleDescription, expectFitsOnPhone, look } from './helpers.ts'

test.skip(!has('src/components/inventory/shared/save-bar.tsx'), 'This checkout has no save bar')

const sizes = { phone: { width: 390, height: 844 }, desktop: { width: 1280, height: 720 } }
const scrollTo = (page: Page, position: 'top' | 'end') =>
  page.evaluate((end) => window.scrollTo(0, end ? document.documentElement.scrollHeight : 0), position === 'end')

/** Nothing lies over the button, and it is completely on the screen. */
async function expectInReach(page: Page, save: Locator) {
  await expect(save).toBeInViewport({ ratio: 1 })
  await save.click({ trial: true })
}

async function openArticle(page: Page) {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.getByRole('heading', { name: 'Bicycle pump', exact: true }).click()
  await expect(page.locator('input[name=name]')).toHaveValue('Bicycle pump')
  await page.waitForLoadState('networkidle')
}

for (const [name, viewport] of Object.entries(sizes)) {
  test(`save an article from everywhere on the page (${name})`, async ({ page }) => {
    await page.setViewportSize(viewport)
    await openArticle(page)
    const save = page.locator('button[form=article-details-form]')
    const bar = page.locator('[data-save-bar]')
    await expectInReach(page, save)
    await look(page, `save-bar-top-${name}`)
    await page.setViewportSize(viewport)
    await scrollTo(page, 'end')
    await expectInReach(page, save)
    await look(page, `save-bar-end-${name}`)
    await page.setViewportSize(viewport)

    // At the end the bar is below the content and hides none of it.
    await scrollTo(page, 'end')
    const content = await bar.evaluate((element) => element.previousElementSibling!.getBoundingClientRect().bottom)
    expect((await bar.boundingBox())!.y).toBeGreaterThanOrEqual(content)
    if (name === 'desktop') {
      const sidebar = (await page.locator('[data-slot=sidebar-container]').boundingBox())!
      expect((await bar.boundingBox())!.x).toBeGreaterThanOrEqual(sidebar.x + sidebar.width - 1)
    }

    // A field that gets the focus doesn't end up behind the bar.
    const description = await articleDescription(page)
    await scrollTo(page, 'top')
    await description.focus()
    const [field, top] = [(await description.boundingBox())!, (await bar.boundingBox())!.y]
    expect(field.y + field.height).toBeLessThanOrEqual(top)
    await expectFitsOnPhone(page)
  })
}

test('show an error of saving next to the button', async ({ page }) => {
  await page.setViewportSize(sizes.phone)
  await openArticle(page)
  await page.route(/\/api\/entries\/[0-9a-f-]{36}/, (route) =>
    route.request().method() === 'GET' ? route.continue() : route.fulfill({ status: 500, json: { detail: 'Out of order' } }))
  await page.locator('input[name=quantity]').fill('7')
  await scrollTo(page, 'end')
  await page.locator('button[form=article-details-form]').click()
  await expect(page.locator('[data-save-bar]').getByRole('alert')).toBeInViewport({ ratio: 1 })
  await look(page, 'save-bar-error')
})

test('the menu on a phone lies above the bar', async ({ page }) => {
  await page.setViewportSize(sizes.phone)
  await openArticle(page)
  await page.locator('[data-slot=sidebar-trigger]').click()
  await expect(page.locator('[data-slot=sidebar][data-mobile=true]')).toBeVisible()
  const covered = await page.locator('[data-save-bar]').evaluate((bar) => {
    const box = bar.getBoundingClientRect()
    return !bar.contains(document.elementFromPoint(box.x + 20, box.y + box.height / 2))
  })
  expect(covered).toBe(true)
})

test('save a new article from the end of the page', async ({ page }) => {
  const name = `Bench vice ${Date.now()}`
  await page.setViewportSize(sizes.phone)
  await page.goto('/app/areas')
  await page.getByRole('heading', { name: 'Garage', exact: true }).click()
  await page.locator('[data-floating-create-button]:visible > button').click()
  await page.locator('[data-floating-create-button]:visible a[href$="/articles/new"]').click()
  await page.locator('input[name=name]').fill(name)
  const save = page.locator('button[form=article-create-form]')
  await expect(save).toHaveText(t(hasText('articleCreate.save') ? 'articleCreate.save' : 'save'))
  await expectInReach(page, save)
  await scrollTo(page, 'end')
  await expectInReach(page, save)
  await look(page, 'save-bar-new')
  await expectFitsOnPhone(page)
  await save.click()
  await expect(page.getByRole('heading', { name, exact: true })).toBeVisible()
})
