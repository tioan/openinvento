import { expect, test, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { Fixtures, call, selectedInventory } from './api.ts'
import { look } from './helpers.ts'

test.skip(!hasText('templates.deleteQuestion.title'), 'the core pages ask with the browser')

/** The confirm dialog of the app. The page and any dialog below it are hidden from roles while it is open. */
const question = (page: Page) => page.getByRole('alertdialog')
const title = (page: Page, key: string) => question(page).getByRole('heading', { name: t(key), exact: true })
const cancelButton = (page: Page) => question(page).getByRole('button', { name: t('actions.cancel'), exact: true })
const actionButton = (page: Page, key: string) => question(page).getByRole('button', { name: t(key), exact: true })
/** The question fades out, and its buttons count for the page until it is gone. */
const gone = (page: Page) => expect(question(page)).toHaveCount(0)

const id = Date.now()
let things: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  things = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test.afterEach(() => things.remove())

/** The menu of a card on an area or shelf page, and "Delete" in it. */
async function deleteFromCard(page: Page, name: string) {
  await page.locator('main').getByText(name, { exact: true }).first().click({ button: 'right' })
  await page.locator('main').getByRole('button', { name: t('actions.delete'), exact: true }).click()
}

test('a question names the thing, and only its own button goes ahead', async ({ page }) => {
  const name = `Clamps ${id}`
  await call(page, 'POST', '/api/entry-templates/', { inventory: things.inventory, type: 'article', name, entry_name: 'Clamp' })
  await page.goto('/app/inventory-settings/templates')
  const row = page.getByRole('main').getByRole('listitem').filter({ hasText: name })
  const remove = row.getByRole('button', { name: t('templates.delete', { name }) })

  await remove.click()
  await expect(title(page, 'templates.deleteQuestion.title')).toBeVisible()
  await expect(question(page)).toContainText(t('templates.deleteQuestion.text', { name }))
  await expect(actionButton(page, 'actions.delete')).toHaveClass(/destructive/)
  await look(page, 'question-template')
  // Enter must not delete by accident: the focus starts on "Cancel".
  await expect(cancelButton(page)).toBeFocused()
  await page.keyboard.press('Enter')
  await gone(page)
  await expect(row).toBeVisible()

  for (const leave of [() => page.keyboard.press('Escape'), () => cancelButton(page).click(), () => page.mouse.click(5, 5)]) {
    await remove.click()
    await expect(title(page, 'templates.deleteQuestion.title')).toBeVisible()
    await leave()
    await gone(page)
    await expect(row).toBeVisible()
  }

  await remove.click()
  await actionButton(page, 'actions.delete').click()
  await gone(page)
  await expect(row).toHaveCount(0)
})

test('what is still in use is a list in the question, on top of the dialog that deletes', async ({ page }) => {
  test.skip(!has('src/utils/delete-in-use.ts'), 'nothing asks before it deletes what is in use')
  const area = await things.entry(`Loft ${id}`, { type: 'area' })
  const box = await things.entry(`Crate ${id}`, { type: 'box', parent: area })
  const drill = await things.entry(`Drill ${id}`, { parent: box })
  await call(page, 'POST', '/api/loans/', { entry: drill, quantity: 1 })
  await page.goto(`/app/areas/${area}`)

  const dialog = page.getByRole('dialog')
  await deleteFromCard(page, `Crate ${id}`)
  await dialog.locator('input[value=with]').check()
  await dialog.locator('button[type=submit]').click()
  await expect(title(page, 'deleteInUse.question.title')).toBeVisible()
  await expect(question(page)).toContainText(t('deleteInUse.title'))
  await expect(question(page).getByRole('listitem')).toHaveText([t('deleteInUse.lent', { names: `Drill ${id}` })])
  await expect(question(page)).toContainText(t('deleteInUse.question.note'))
  await expect(cancelButton(page)).toBeFocused()
  await look(page, 'question-in-use')

  // Escape closes the question alone: the dialog below it is as it was.
  await page.keyboard.press('Escape')
  await gone(page)
  await expect(dialog.locator('input[value=with]')).toBeChecked()

  await dialog.locator('button[type=submit]').click()
  await actionButton(page, 'actions.delete').click()
  await gone(page)
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('main').getByText(`Crate ${id}`, { exact: true })).toHaveCount(0)
  await things.remove([box, drill])
})

test('the page of a shelf asks before it deletes an article, and again when the article is lent out', async ({ page }) => {
  test.skip(!has('src/routes/inventory/ShelfPage.tsx') || !has('src/utils/delete-in-use.ts'), 'needs shelves and the question about what is in use')
  const area = await things.entry(`Workshop ${id}`, { type: 'area' })
  const shelf = await things.entry(`Rack ${id}`, { type: 'shelf', parent: area })
  const plane = await things.entry(`Plane ${id}`, { parent: shelf, quantity: 2 })
  await call(page, 'POST', '/api/loans/', { entry: plane, quantity: 1 })
  await page.goto(`/app/shelves/${shelf}`)
  const card = page.locator('main').getByText(`Plane ${id}`, { exact: true })
  await expect(page.getByRole('main').getByRole('link', { name: t('boxes.backToArea'), exact: true })).toHaveAttribute('href', `/app/areas/${area}`)

  await deleteFromCard(page, `Plane ${id}`)
  await expect(title(page, 'areas.detail.deleteQuestion.titleArticle')).toBeVisible()
  await expect(question(page)).toContainText(t('areas.detail.deleteQuestion.text', { name: `Plane ${id}` }))
  await look(page, 'question-shelf')
  await cancelButton(page).click()
  await gone(page)
  await expect(card.first()).toBeVisible()

  // The second question follows the first one, and cancelling it keeps the article too.
  await deleteFromCard(page, `Plane ${id}`)
  await actionButton(page, 'actions.delete').click()
  await expect(title(page, 'deleteInUse.question.title')).toBeVisible()
  await expect(question(page).getByRole('listitem')).toHaveText([t('deleteInUse.lent', { names: `Plane ${id}` })])
  await cancelButton(page).click()
  await gone(page)
  await expect(card.first()).toBeVisible()

  await deleteFromCard(page, `Plane ${id}`)
  await actionButton(page, 'actions.delete').click()
  await expect(title(page, 'deleteInUse.question.title')).toBeVisible()
  await actionButton(page, 'actions.delete').click()
  await gone(page)
  await expect(card).toHaveCount(0)
  await things.remove([plane])
})

test('the list of collected entries asks before it is emptied, but not for a single entry', async ({ page }) => {
  test.skip(!has('src/routes/inventory/CollectedEntriesPage.tsx'), 'there is no list of collected entries')
  const names = [`Awl ${id}`, `Burin ${id}`]
  const entries = []
  for (const name of names) entries.push({ uuid: await things.entry(name), name, type: 'article' })
  // The list is kept for the tab, per inventory.
  await page.evaluate(([inventory, collected]) => sessionStorage.setItem(`openinvento:collected:${inventory}`, collected), [things.inventory, JSON.stringify(entries)])
  await page.goto('/app/selection')
  const rows = page.getByRole('main').getByRole('listitem').filter({ has: page.getByRole('button') })
  const clear = page.getByRole('button', { name: t('collected.clear'), exact: true })
  await expect(rows).toHaveCount(2)

  // The page is below "QR & Barcodes" and leads back to it.
  const back = page.getByRole('main').getByRole('link', { name: t('manageCodes.title'), exact: true })
  await expect(back).toHaveAttribute('href', '/app/codemanagement')
  await look(page, 'collected-back-link')

  await clear.click()
  await expect(title(page, 'collected.clearQuestion.title')).toBeVisible()
  await expect(question(page)).toContainText(t('collected.clearQuestion.text', { count: 2 }))
  await look(page, 'question-empty-list')
  await cancelButton(page).click()
  await gone(page)
  await expect(rows).toHaveCount(2)

  // One entry goes as with the button of its row, without a question.
  await page.getByRole('button', { name: t('collected.remove', { name: names[0] }), exact: true }).click()
  await expect(rows).toHaveCount(1)
  await clear.click()
  await expect(page.getByText(t('collected.empty'))).toBeVisible()
  await expect(question(page)).toHaveCount(0)

  await back.click()
  await expect(page).toHaveURL(/\/app\/codemanagement$/)
})

test('the trash button of a saved secret asks, because it deletes without "Save settings"', async ({ page }) => {
  test.skip(!has('modules/stocktake/index.ts'), 'no module with a generated settings form')
  // No module of the app has a secret among its settings, so the server's answer is made up.
  const field = { key: 'token', label: 'Access token', description: '', options: [], min: null, max: null, type: 'secret', has_value: true, needs_value: false }
  const sent: unknown[] = []
  await page.route('**/api/modules/stocktake/settings/**', async (route) => {
    if (route.request().method() === 'PATCH') {
      sent.push(route.request().postDataJSON())
      field.has_value = false
    }
    await route.fulfill({ json: { fields: [field] } })
  })
  await page.goto('/app/inventory-settings')
  await page.getByRole('main').getByRole('button', { name: t('modules.stocktake.name') }).click()
  const remove = page.getByRole('button', { name: t('settings.moduleSettings.removeSecret', { label: 'Access token' }), exact: true })

  await remove.click()
  await expect(title(page, 'settings.moduleSettings.removeSecretQuestion.title')).toBeVisible()
  await expect(question(page)).toContainText(t('settings.moduleSettings.removeSecretQuestion.text', { label: 'Access token' }))
  await look(page, 'question-secret')
  await cancelButton(page).click()
  await gone(page)
  expect(sent).toEqual([])

  await remove.click()
  await actionButton(page, 'actions.remove').click()
  await gone(page)
  await expect(remove).toHaveCount(0)
  expect(sent).toEqual([{ token: null }])
})
