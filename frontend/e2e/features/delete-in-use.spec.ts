import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { Fixtures, call, selectedInventory } from './api.ts'
import { answerQuestions, expectAsked } from './helpers.ts'

test.skip(!has('src/utils/delete-in-use.ts'), 'nothing asks before it deletes what is in use')

let things: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  things = new Fixtures(page, (await selectedInventory(page)).uuid)
})

/** Answers the next questions one after the other. Returns what each of them said, once it was asked. */
async function answer(page: Page, ...answers: boolean[]) {
  const asked: string[][] = []
  // In this order: together, the first call would still set up the page while the others queue their answers.
  for (const accept of answers) asked.push(await answerQuestions(page, { accept }))
  return asked
}

const lend = (page: Page, entry: string) => call(page, 'POST', '/api/loans/', { entry, quantity: 1 })
const deleteButton = (page: Page) => page.locator('main').getByRole('button', { name: t('articles.page.delete'), exact: true })

test('an article that is lent out is only deleted after a second question', async ({ page }) => {
  const area = await things.entry('Lending shelf room', { type: 'area' })
  const ladder = await things.entry('Folding ladder', { parent: area, quantity: 2 })
  await lend(page, ladder)
  await page.goto(`/app/articles/${ladder}`)

  const no = await answer(page, true, false)
  await deleteButton(page).click()
  await expectAsked(page, no[1])
  expect(no[1][0]).toContain(t('deleteInUse.lent', { names: 'Folding ladder' }))
  await page.reload()
  await expect(page.locator('input[name=name]')).toHaveValue('Folding ladder')

  const yes = await answer(page, true, true)
  await deleteButton(page).click()
  await expectAsked(page, yes[1])
  await expect(page).toHaveURL(new RegExp(`/app/areas/${area}$`))
  await expect(page.getByText('Folding ladder')).toHaveCount(0)
  await things.remove([ladder])
})

test('an article that nobody needs is deleted after one question', async ({ page }) => {
  const area = await things.entry('Quiet room', { type: 'area' })
  const rope = await things.entry('Old rope', { parent: area })
  await page.goto(`/app/articles/${rope}`)
  // A second question would be cancelled, and the article would stay.
  const [once, more] = await answer(page, true, false)
  await deleteButton(page).click()
  await expect(page).toHaveURL(new RegExp(`/app/areas/${area}$`))
  expect(once).toHaveLength(1)
  expect(more).toEqual([])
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
  const [no] = await answer(page, false)
  await dialog.locator('button[type=submit]').click()
  await expectAsked(page, no)
  expect(no[0]).toContain('Desk lamp')

  // Its contents move to the area, so nothing in use is lost and nobody asks.
  const [quiet] = await answer(page, false)
  await dialog.locator('input[value=keep]').check()
  await dialog.locator('button[type=submit]').click()
  await expect(dialog).toHaveCount(0)
  expect(quiet).toEqual([])
  await expect(page.locator('main').getByText('Desk lamp')).toBeVisible()
  await things.remove([box])
})
