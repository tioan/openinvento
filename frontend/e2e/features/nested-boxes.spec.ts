import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { button, expectFitsOnPhone, menuAction } from './helpers.ts'

test.skip(!has('src/utils/boxes.ts'), 'no nested boxes')

const card = (page: Page, name: string) => page.getByRole('main').getByRole('heading', { name, exact: true, level: 3 })
const dialog = (page: Page) => page.getByRole('dialog')

async function openArea(page: Page, name = 'Garage') {
  await page.goto('/app/areas')
  await page.getByRole('heading', { name, exact: true }).click()
  await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
}

/** Create a box on the area page or on the page of a box. */
async function createBox(page: Page, name: string) {
  await page.getByRole('main').getByRole('button', { name: t('areas.detail.actions.box'), exact: true }).click()
  await dialog(page).locator('input[name=name]').fill(name)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(card(page, name)).toBeVisible()
}

async function openBox(page: Page, name: string) {
  await card(page, name).click()
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
}

async function drag(page: Page, from: string, to: string) {
  const source = (await card(page, from).boundingBox())!
  const target = (await card(page, to).boundingBox())!
  await page.mouse.move(source.x + 5, source.y + 5)
  await page.mouse.down()
  await page.waitForTimeout(400) // a drag starts after a delay
  await page.mouse.move(target.x + 5, target.y + 5, { steps: 15 })
  await page.waitForTimeout(200)
  await page.mouse.up()
}

test('boxes inside boxes', async ({ page }) => {
  test.setTimeout(60_000)
  const id = Date.now()
  const [outer, middle, inner] = [`Outer ${id}`, `Middle ${id}`, `Inner ${id}`]
  const article = `Screw ${id}`

  await openArea(page)
  const garage = new URL(page.url()).pathname
  await createBox(page, outer)
  await openBox(page, outer)
  await expect(page.getByText(t('boxes.empty'))).toBeVisible()
  await createBox(page, middle)
  await openBox(page, middle)
  await createBox(page, inner)
  await expectFitsOnPhone(page)
  await openBox(page, inner)

  // An article in the inner box only shows there.
  await page.locator('[data-floating-create-button]:visible > button').click()
  await page.locator('[data-floating-create-button]:visible a[href*="/articles/new"]').click()
  await expect(page.locator('main')).toContainText(`${outer} / ${middle} / ${inner}`)
  await page.locator('input[name=name]').fill(article)
  await page.locator('button[form=article-create-form]').click()
  await page.waitForURL(/\/app\/(areas|boxes)\/[0-9a-f-]+$/)
  await page.goto(garage)
  await expect(card(page, outer)).toBeVisible()
  for (const name of [middle, inner, article]) await expect(card(page, name)).toHaveCount(0)
  await openBox(page, outer)
  await expect(card(page, middle)).toBeVisible()
  for (const name of [inner, article]) await expect(card(page, name)).toHaveCount(0)
  await openBox(page, middle)
  await openBox(page, inner)
  await expect(card(page, article)).toBeVisible()

  // The article page names the box with its path.
  await card(page, article).click()
  await expect(page.locator('select[name=box] option:checked')).toHaveText(`${outer} / ${middle} / ${inner}`)
  await page.goBack()

  // The link back goes one box up each time and to the area at the end.
  await page.getByRole('link', { name: t('boxes.backToBox', { name: middle }) }).click()
  await page.getByRole('link', { name: t('boxes.backToBox', { name: outer }) }).click()
  await expect(page.getByRole('heading', { name: outer, level: 1 })).toBeVisible()

  // A box can't be moved into itself or a box inside it.
  await button(page, 'boxes.editBox').click()
  const outerBox = dialog(page).locator('select[name=parent_box]')
  await expect(outerBox).toBeEnabled()
  await expect(outerBox.locator('option', { hasText: String(id) })).toHaveCount(0)
  await page.keyboard.press('Escape')

  // Renaming keeps the place, and another outer box can be picked.
  await openBox(page, middle)
  await openBox(page, inner)
  await button(page, 'boxes.editBox').click()
  await expect(outerBox).toBeEnabled()
  await expect(outerBox.locator('option:checked')).toHaveText(`${outer} / ${middle}`)
  await dialog(page).locator('input[name=name]').fill(`${inner} new`)
  await dialog(page).locator('button[type=submit]').click()
  await expect(page.getByRole('heading', { name: `${inner} new`, level: 1 })).toBeVisible()
  await expect(page.getByRole('link', { name: t('boxes.backToBox', { name: middle }) })).toBeVisible()
  await button(page, 'boxes.editBox').click()
  await expect(outerBox).toBeEnabled()
  await outerBox.selectOption({ label: outer })
  await dialog(page).locator('button[type=submit]').click()
  await page.getByRole('link', { name: t('boxes.backToBox', { name: outer }) }).click()
  await expect(card(page, `${inner} new`)).toBeVisible()

  // Drag it back into the other box.
  await drag(page, `${inner} new`, middle)
  await expect(card(page, `${inner} new`)).toHaveCount(0)
  await openBox(page, middle)
  await expect(card(page, `${inner} new`)).toBeVisible()

  // Deleting only the box moves its contents one box up.
  await page.getByRole('link', { name: t('boxes.backToBox', { name: outer }) }).click()
  await card(page, middle).click({ button: 'right' })
  await menuAction(page, 'actions.delete').click()
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(card(page, middle)).toHaveCount(0)
  await expect(card(page, `${inner} new`)).toBeVisible()
})

test('the dialog of a box fits with a long path', async ({ page }) => {
  const id = Date.now()
  const outer = `A very long name for the outer box in the garage ${id}`
  const inner = `Another very long name for the inner box ${id}`
  // Not in the garage, which phone.spec.ts checks: a long name is too wide there without #323.
  await openArea(page, 'Kitchen')
  await createBox(page, outer)
  await openBox(page, outer)
  await createBox(page, inner)
  await openBox(page, inner)
  await createBox(page, `Last ${id}`)
  await openBox(page, `Last ${id}`)
  await button(page, 'boxes.editBox').click()
  await expect(dialog(page).locator('select[name=parent_box]')).toBeEnabled()
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 844 })
    await page.waitForTimeout(300)
    const frame = (await dialog(page).boundingBox())!
    for (const element of ['button[type=submit]', 'select[name=parent_box]', 'input[name=name]']) {
      const box = (await dialog(page).locator(element).boundingBox())!
      expect.soft(box.x + box.width, `${element} at ${width}`).toBeLessThanOrEqual(frame.x + frame.width)
    }
  }
})

test('a box stays where it is if the places for it can not be loaded', async ({ page }) => {
  const id = Date.now()
  const [outer, inner] = [`Stays ${id}`, `Kept ${id}`]
  await openArea(page)
  await createBox(page, outer)
  await openBox(page, outer)
  await createBox(page, inner)
  await openBox(page, inner)
  await page.route(/\/api\/entries\/\?.*type=shelf/, (route) => route.abort())
  await button(page, 'boxes.editBox').click()
  await expect(dialog(page).getByRole('alert')).toHaveText(t('areas.detail.errors.load'))
  await expect(dialog(page).locator('select[name=parent_box]')).toBeDisabled()
  await dialog(page).locator('input[name=name]').fill(`${inner} new`)
  await dialog(page).locator('button[type=submit]').click()
  await expect(page.getByRole('heading', { name: `${inner} new`, level: 1 })).toBeVisible()
  await expect(page.getByRole('link', { name: t('boxes.backToBox', { name: outer }) })).toBeVisible()
})

test('a box on a shelf with a box inside it', async ({ page }) => {
  const id = Date.now()
  const [shelf, outer, inner] = [`Shelf ${id}`, `On shelf ${id}`, `In box ${id}`]
  await openArea(page)
  const garage = new URL(page.url()).pathname
  await page.getByRole('main').getByRole('button', { name: t('areas.detail.actions.shelf'), exact: true }).click()
  await dialog(page).locator('input[name=name]').fill(shelf)
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await createBox(page, outer)
  await openBox(page, outer)
  await createBox(page, inner)

  // Move the outer box to the shelf: the inner one comes along and is not listed there.
  await button(page, 'boxes.editBox').click()
  await expect(dialog(page).locator('select[name=shelf]')).toBeEnabled()
  await dialog(page).locator('select[name=shelf]').selectOption({ label: shelf })
  await dialog(page).locator('button[type=submit]').click()
  await expect(dialog(page)).toHaveCount(0)
  await page.goto(garage)
  await expect(card(page, outer)).toBeVisible()
  await expect(card(page, inner)).toHaveCount(0)
  await openBox(page, outer)
  await expect(card(page, inner)).toBeVisible()
})
