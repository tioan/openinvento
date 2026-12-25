import { expect, test, type Dialog, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { Fixtures, call, selectedInventory } from './api.ts'

test.skip(!has('src/utils/delete-in-use.ts'), 'nothing asks before it deletes what is in use')

let things: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  things = new Fixtures(page, (await selectedInventory(page)).uuid)
})

/** Answers the questions one after the other and collects what they said. */
function answer(page: Page, ...answers: boolean[]) {
  const questions: string[] = []
  const listener = async (dialog: Dialog) => {
    questions.push(dialog.message())
    await (answers[questions.length - 1] ? dialog.accept() : dialog.dismiss())
  }
  page.on('dialog', listener)
  return { questions, stop: () => page.off('dialog', listener) }
}

const lend = (page: Page, entry: string) => call(page, 'POST', '/api/loans/', { entry, quantity: 1 })
const deleteButton = (page: Page) => page.locator('main').getByRole('button', { name: t('articles.page.delete'), exact: true })

test('an article that is lent out is only deleted after a second question', async ({ page }) => {
  const area = await things.entry('Lending shelf room', { type: 'area' })
  const ladder = await things.entry('Folding ladder', { parent: area, quantity: 2 })
  await lend(page, ladder)
  await page.goto(`/app/articles/${ladder}`)

  const no = answer(page, true, false)
  await deleteButton(page).click()
  await expect.poll(() => no.questions.length).toBe(2)
  no.stop()
  expect(no.questions[1]).toContain(t('deleteInUse.lent', { names: 'Folding ladder' }))
  await page.reload()
  await expect(page.locator('input[name=name]')).toHaveValue('Folding ladder')

  const yes = answer(page, true, true)
  await deleteButton(page).click()
  await expect(page).toHaveURL(new RegExp(`/app/areas/${area}$`))
  yes.stop()
  await expect(page.getByText('Folding ladder')).toHaveCount(0)
  await things.remove([ladder])
})

test('an article that nobody needs is deleted after one question', async ({ page }) => {
  const area = await things.entry('Quiet room', { type: 'area' })
  const rope = await things.entry('Old rope', { parent: area })
  await page.goto(`/app/articles/${rope}`)
  const once = answer(page, true)
  await deleteButton(page).click()
  await expect(page).toHaveURL(new RegExp(`/app/areas/${area}$`))
  once.stop()
  expect(once.questions).toHaveLength(1)
  await things.remove([rope])
})

test('a box is not deleted with something in it that is lent out, but without it', async ({ page }) => {
  const area = await things.entry('Attic', { type: 'area' })
  const box = await things.entry('Moving box', { type: 'box', parent: area })
  const lamp = await things.entry('Desk lamp', { parent: box })
  await lend(page, lamp)
  await page.goto(`/app/areas/${area}`)

  const dialog = page.getByRole('dialog')
  const open = async () => {
    await page.locator('main').getByText('Moving box', { exact: true }).first().click({ button: 'right' })
    await page.locator('main').getByRole('button', { name: t('actions.delete'), exact: true }).click()
    await expect(dialog).toBeVisible()
  }
  await open()
  await dialog.locator('input[value=with]').check()
  const no = answer(page, false)
  await dialog.locator('button[type=submit]').click()
  await expect.poll(() => no.questions.length).toBe(1)
  no.stop()
  expect(no.questions[0]).toContain('Desk lamp')

  // Its contents move to the area, so nothing in use is lost and nobody asks.
  const quiet = answer(page)
  await dialog.locator('input[value=keep]').check()
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  quiet.stop()
  expect(quiet.questions).toEqual([])
  await expect(page.locator('main').getByText('Desk lamp')).toBeVisible()
  await things.remove([box])
})
