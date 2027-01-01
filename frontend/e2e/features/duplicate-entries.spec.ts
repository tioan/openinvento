import { expect, test, type Page } from '@playwright/test'
import { hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { answerQuestions, button, expectFitsOnPhone, look } from './helpers.ts'

test.skip(!hasText('duplicate.count'), 'only articles can be duplicated')

let fixtures: Fixtures
let area: string
let place: string

test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  place = `Hall ${Date.now()} A`
  area = await fixtures.entry(place, { type: 'area' })
})

test.afterEach(() => fixtures.remove())

const heading = (page: Page, name: string) => page.getByRole('heading', { name, exact: true, level: 1 })
const dialog = (page: Page) => page.getByRole('dialog')
const submit = (page: Page) => dialog(page).locator('button[type=submit]')
const count = (page: Page) => dialog(page).locator('input[name=count]')
const nameField = (page: Page) => dialog(page).locator('input[name=name]')
const contents = (page: Page, choice: string) => dialog(page).locator(`input[name=contents][value=${choice}]`)

type Stored = { uuid: string; name: string; parent: string | null; type: string }

/** The names of what is directly in an entry. */
async function inside(page: Page, parent: string) {
  const { uuid } = await selectedInventory(page)
  const entries: Stored[] = await call(page, 'GET', `/api/entries/?inventory=${uuid}`)
  return entries.filter((entry) => entry.parent === parent).map(({ name }) => name).sort()
}

async function open(page: Page, path: string, uuid: string, name: string) {
  await page.goto(`/app/${path}/${uuid}`)
  await expect(heading(page, name)).toBeVisible()
  await page.waitForLoadState('networkidle')
}

async function openDialog(page: Page) {
  await button(page, 'articles.page.duplicate').click()
  await expect(submit(page)).toBeEnabled()
}

test('several copies of a numbered box count on, and can be deleted together', async ({ page }) => {
  const box = await fixtures.entry('Bin 03', { type: 'box', parent: area })
  await fixtures.entry('Bin 05', { type: 'box', parent: area })
  await open(page, 'boxes', box, 'Bin 03')

  await openDialog(page)
  await expect(nameField(page)).toHaveValue(t('articles.page.copyName', { name: 'Bin 03' }))
  // Nothing is in the box.
  await expect(contents(page, 'none')).toHaveCount(0)
  await count(page).fill('3')
  await expect(nameField(page)).toHaveValue('Bin 03')
  const names = dialog(page).locator('[data-copy-names]')
  await expect(names).toHaveText(t('duplicate.names', { first: 'Bin 04', last: 'Bin 07' }))
  await look(page, 'duplicate-several')
  await expectFitsOnPhone(page)
  await nameField(page).fill('Tray')
  await expect(names).toHaveText(t('duplicate.names', { first: 'Tray', last: 'Tray 3' }))
  await nameField(page).fill('Bin 03')
  await expect(names).toHaveText(t('duplicate.names', { first: 'Bin 04', last: 'Bin 07' }))
  await submit(page).click()

  await expect(dialog(page).getByRole('link')).toHaveText(['Bin 04', 'Bin 06', 'Bin 07'])
  await look(page, 'duplicate-several-done')
  await expectFitsOnPhone(page)
  expect(await inside(page, area)).toEqual(['Bin 03', 'Bin 04', 'Bin 05', 'Bin 06', 'Bin 07'])

  await answerQuestions(page)
  await dialog(page).getByRole('button', { name: t('duplicate.deleteCopies') }).click()
  await look(page, 'question-copies')
  await expect(dialog(page)).toHaveCount(0)
  expect(await inside(page, area)).toEqual(['Bin 03', 'Bin 05'])
})

test('labels of several copies can be printed right away', async ({ page }) => {
  const name = `Crate ${Date.now()} B`
  const box = await fixtures.entry(name, { type: 'box', parent: area })
  await fixtures.entry(`Other ${name}`, { type: 'box', parent: area })
  await open(page, 'boxes', box, name)
  await openDialog(page)
  await count(page).fill('2')
  await expect(dialog(page).locator('[data-copy-names]')).toBeVisible()
  await submit(page).click()
  await expect(dialog(page).getByRole('link')).toHaveCount(2)
  await submit(page).click()

  await expect(page).toHaveURL(/\/app\/codemanagement$/)
  // Only the two copies are selected.
  const checked = page.locator('input[type=checkbox]:checked')
  const copy = t('articles.page.copyName', { name })
  await expect(page.getByRole('main').getByText(copy, { exact: true })).toBeVisible()
  await expect(page.getByRole('main').locator('label').filter({ has: checked }).filter({ hasText: name })).toHaveCount(2)
  await expect(page.getByRole('main').locator('label').filter({ has: checked }).filter({ hasText: 'Other' })).toHaveCount(0)
})

test('a shelf is copied empty, with its boxes or with everything', async ({ page }) => {
  const shelf = await fixtures.entry('Rack', { type: 'shelf', parent: area })
  const box = await fixtures.entry('Case', { type: 'box', parent: shelf })
  await fixtures.entry('Pocket', { type: 'box', parent: box })
  await fixtures.entry('Nail', { parent: box })

  const copyName = t('articles.page.copyName', { name: 'Rack' })
  for (const [choice, expected] of [['none', []], ['containers', ['Pocket']], ['all', ['Nail', 'Pocket']]] as const) {
    await open(page, 'shelves', shelf, 'Rack')
    await openDialog(page)
    await expect(contents(page, 'none')).toBeChecked()
    await contents(page, choice).check()
    if (choice === 'all') {
      await look(page, 'duplicate-shelf')
      await expectFitsOnPhone(page)
    }
    await expect(submit(page)).toBeEnabled()
    await submit(page).click()
    await expect(heading(page, copyName)).toBeVisible()
    await expect(page.getByRole('status').filter({ hasText: t('duplicate.notice') })).toBeVisible()

    const copy = new URL(page.url()).pathname.split('/').pop()!
    expect(await inside(page, copy)).toEqual(choice === 'none' ? [] : ['Case'])
    if (choice !== 'none') {
      const { uuid } = await selectedInventory(page)
      const entries: Stored[] = await call(page, 'GET', `/api/entries/?inventory=${uuid}`)
      const copiedBox = entries.find((entry) => entry.parent === copy)!
      expect(await inside(page, copiedBox.uuid)).toEqual(expected)
    }
    if (choice === 'all') await look(page, 'duplicate-shelf-copy')

    await answerQuestions(page)
    await button(page, 'articles.page.deleteCopy').click()
    if (choice === 'all') await look(page, 'question-copy')
    await expect(page).toHaveURL(new RegExp(shelf))
    await expect(heading(page, 'Rack')).toBeVisible()
    await expect(page.getByText(t('duplicate.notice'))).toHaveCount(0)
    // With what was in it, instead of leaving that in the area.
    expect(await inside(page, area)).toEqual(['Rack'])
  }
})

test('a late answer for the original does not show it on the page of the copy', async ({ page }) => {
  const shelf = await fixtures.entry('Slow rack', { type: 'shelf', parent: area })
  const copyName = t('articles.page.copyName', { name: 'Slow rack' })
  await open(page, 'shelves', shelf, 'Slow rack')
  await openDialog(page)
  // The page loads the original once more when the copy is there. That answer comes after the one for the copy.
  let release = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  const loadsOriginal = (url: URL) => url.pathname === '/api/entries/' && url.searchParams.get('ids') === shelf
  await page.route(loadsOriginal, async (route) => {
    await held
    await route.continue()
  })
  const late = page.waitForResponse((response) => loadsOriginal(new URL(response.url())))
  await submit(page).click()
  await expect(heading(page, copyName)).toBeVisible()
  release()
  await (await late).finished()
  await page.waitForLoadState('networkidle')
  await expect(heading(page, copyName)).toBeVisible()
  await expect(heading(page, 'Slow rack')).toHaveCount(0)
})

test('an area is copied from its page', async ({ page }) => {
  await fixtures.entry('Bench', { type: 'shelf', parent: area })
  await open(page, 'areas', area, place)
  await openDialog(page)
  await contents(page, 'all').check()
  await expect(submit(page)).toBeEnabled()
  await submit(page).click()
  await expect(heading(page, t('articles.page.copyName', { name: place }))).toBeVisible()
  const copy = new URL(page.url()).pathname.split('/').pop()!
  expect(await inside(page, copy)).toEqual(['Bench'])
  await expectFitsOnPhone(page)
  await call(page, 'DELETE', `/api/entries/${copy}/`)
})

test('too many new entries are refused before anything is created', async ({ page }) => {
  const box = await fixtures.entry('Full', { type: 'box', parent: area })
  for (const number of [1, 2, 3, 4]) await fixtures.entry(`Screw ${number}`, { parent: box })
  await open(page, 'boxes', box, 'Full')
  await openDialog(page)
  await contents(page, 'all').check()
  await count(page).fill('41')
  await expect(dialog(page).getByRole('alert')).toHaveText(t('duplicate.tooMany', { entries: 205, max: 200 }))
  await expect(submit(page)).toBeDisabled()
  await count(page).fill('40')
  await expect(dialog(page).getByRole('alert')).toHaveCount(0)
  await expect(submit(page)).toBeEnabled()
  await dialog(page).getByRole('button', { name: t('actions.cancel') }).click()
  await expect(dialog(page)).toHaveCount(0)
  expect(await inside(page, area)).toEqual(['Full'])
})
