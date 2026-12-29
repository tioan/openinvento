import { readFileSync } from 'node:fs'
import { expect, test, type Locator, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { call, Fixtures } from './api.ts'
import { button, expectNoSidewaysScrolling, look } from './helpers.ts'
import {
  answerOf, assign, batchesOf, counted, deleteInventory, freeCodes, lookAt, newBatch, newInventory, readCodes, screens, selectInventory, shown, type Batch,
} from './labels.ts'

test.skip(!has('src/components/labels/LabelsInAdvance.tsx'), 'no labels in advance')

const text = (key: string, values?: Record<string, string | number>) => t(`labelBatches.${key}`, values)

let inventory: string
let fixtures: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  inventory = await newInventory(page, `Labels ${Date.now()}`)
  await selectInventory(page, inventory)
  fixtures = new Fixtures(page, inventory)
})
test.afterEach(({ page }) => deleteInventory(page, inventory))

const section = (page: Page) => page.getByTestId('labels-in-advance')
const rows = (page: Page) => section(page).getByTestId('label-batch')
/** A select. The text of its label has the choices in it, so an exact name finds nothing. */
const choice = (root: Locator, key: string) => root.locator('label').filter({ hasText: new RegExp(`^${text(key).replace(/[()]/g, '\\$&')}`) }).getByRole('combobox')
const field = (root: Locator, key: string, unit = '') => root.getByLabel(`${text(key)}${unit}`, { exact: true })
const create = (page: Page) => section(page).getByRole('button', { name: text('create'), exact: true })
const status = (page: Page, message: string) => section(page).getByRole('status').filter({ hasText: message })
const startAt = (root: Locator, position: number) => root.getByTestId('start-position').getByRole('button', { name: text('sheet.startAt', { position }), exact: true })
const rowAction = (row: Locator, key: string) => row.getByRole('button', { name: new RegExp(`^${text(key, { date: '' }).trim()}`) })
const counts = (assigned: number, total: number) => text('assignedOf', { assigned, total, free: total - assigned })

async function openSection(page: Page) {
  await page.goto('/app/codemanagement')
  await section(page).getByRole('button', { name: text('title'), exact: true }).click()
  await expect(choice(section(page), 'sheet.format')).toBeVisible()
}

/** Clicks, and returns what was sent and the PDF. It opens in a tab of its own. */
async function pdfOf(page: Page, control: Locator, end: string | RegExp) {
  const answer = answerOf(page, 'POST', end)
  const tab = page.waitForEvent('popup')
  await control.click()
  const response = await answer
  expect(response.status()).toBe(200)
  expect(response.headers()['content-type']).toBe('application/pdf')
  await tab
  return response.request().postDataJSON()
}

const files = (page: Page) => {
  const saved: { name: string; content: Promise<Buffer> }[] = []
  page.on('download', (download) => saved.push({ name: download.suggestedFilename(), content: download.path().then((path) => readFileSync(path)) }))
  return saved
}

for (const { name: screen, viewport } of screens) {
  test.describe(screen, () => {
    test.use({ viewport })

    test('a used sticker sheet and a full one', async ({ page }) => {
      let asked = 0
      page.on('request', (request) => { if (request.url().includes('/api/codes/batches/')) asked += 1 })
      await page.goto('/app/codemanagement')
      await expect(section(page)).toBeVisible()
      await expect(choice(section(page), 'sheet.format')).toHaveCount(0)
      expect(asked, 'nothing is loaded while the section is closed').toBe(0)
      await openSection(page)
      await expect(section(page).getByText(text('none'))).toBeVisible()
      await choice(section(page), 'sheet.format').selectOption('herma-10107')
      await expectNoSidewaysScrolling(page)

      await field(section(page), 'sheets').fill('2')
      await expect(section(page).getByText(counted('labelBatches.labelsOnSheets', 132))).toBeVisible()
      // The last one is only reached by scrolling inside of the page that is drawn here.
      await startAt(section(page), 66).click()
      await expect(section(page).getByText(counted('labelBatches.labelsOnSheets', 67))).toBeVisible()
      await startAt(section(page), 3).click()
      await expect(startAt(section(page), 3)).toHaveAttribute('aria-pressed', 'true')
      await expect(field(section(page), 'sheet.start')).toHaveValue('3')
      await field(section(page), 'note').fill('Blue box, second shelf')
      await lookAt(page, choice(section(page), 'sheet.format'), 'codes-sheet')
      const made = answerOf(page, 'POST', '/api/codes/batches/')
      const sent = await pdfOf(page, create(page), '/sheet/')
      expect((await made).request().postDataJSON()).toEqual({ inventory, count: 130, note: 'Blue box, second shelf' })
      expect(sent).toMatchObject({ paper: 'sheet', sheet: { format: 'herma-10107', start: 3, shift_right: 0, shift_down: 0 } })

      await expect(status(page, counted('labelBatches.created', 130))).toBeVisible()
      await expect(rows(page)).toHaveCount(1)
      await expect(rows(page)).toContainText(counts(0, 130))
      await expect(rows(page)).toContainText('Blue box, second shelf')
      await expect(field(section(page), 'note')).toHaveValue('')
      await rows(page).scrollIntoViewIfNeeded()
      await look(page, 'codes-created')
      await expectNoSidewaysScrolling(page)
    })

    test('a number of labels, on a sheet and on a roll', async ({ page }) => {
      await openSection(page)
      await choice(section(page), 'sheet.format').selectOption('herma-4346')
      await choice(section(page), 'unit').selectOption('labels')
      await field(section(page), 'labels').fill('501')
      await expect(create(page)).toBeDisabled()
      await expect(section(page).getByText(text('sheet.errors.range', { min: 1, max: 500 }))).toBeVisible()
      await field(section(page), 'labels').fill('5')
      await field(section(page), 'sheet.start').fill('49')
      await expect(field(section(page), 'sheet.start')).toHaveAttribute('aria-invalid', 'true')
      await create(page).click()
      expect(await batchesOf(page, inventory)).toHaveLength(0)

      // A roll has one label per page, so there is nothing to choose about sheets.
      await choice(section(page), 'sheet.format').selectOption('roll-dk11209')
      await expect(section(page).getByTestId('start-position')).toHaveCount(0)
      await expect(choice(section(page), 'unit')).toHaveCount(0)
      const sent = await pdfOf(page, create(page), '/sheet/')
      expect(sent.sheet).toMatchObject({ format: 'roll-dk11209', start: 1 })
      expect(await batchesOf(page, inventory)).toMatchObject([{ count: 5, unassigned: 5 }])

      // One sheet has 66 labels, so 8 of them are more than a batch may have.
      await choice(section(page), 'sheet.format').selectOption('herma-10107')
      await choice(section(page), 'unit').selectOption('sheets')
      await field(section(page), 'sheets').fill('8')
      await expect(section(page).getByText(text('sheet.errors.range', { min: 1, max: 7 }))).toBeVisible()
      await expect(create(page)).toBeDisabled()
    })

    test('the test page, and what is remembered for each format', async ({ page }) => {
      await openSection(page)
      await choice(section(page), 'sheet.format').selectOption('herma-10003')
      await field(section(page), 'sheet.start').fill('7')
      await field(section(page), 'sheet.shiftRight', ' (mm)').fill('1.5')
      await field(section(page), 'sheet.shiftDown', ' (mm)').fill('-0.55')
      const testPage = section(page).getByRole('button', { name: text('sheet.testPage'), exact: true })
      await testPage.click()
      await expect(section(page).getByText(text('sheet.errors.tenth'))).toBeVisible()
      await field(section(page), 'sheet.shiftDown', ' (mm)').fill('-0.5')
      const sent = await pdfOf(page, testPage, '/api/codes/sheet-test/')
      expect(sent.sheet).toMatchObject({ format: 'herma-10003', start: 7, shift_right: 1.5, shift_down: -0.5 })
      expect(await batchesOf(page, inventory), 'a test page uses no codes').toHaveLength(0)

      await openSection(page)
      await expect(choice(section(page), 'sheet.format')).toHaveValue('herma-10003')
      await expect(field(section(page), 'sheet.shiftRight', ' (mm)')).toHaveValue('1.5')
      await expect(field(section(page), 'sheet.shiftDown', ' (mm)')).toHaveValue('-0.5')
      // The next sheet has other free labels.
      await expect(field(section(page), 'sheet.start')).toHaveValue('1')
      await choice(section(page), 'sheet.format').selectOption('paper-a4-32')
      await expect(field(section(page), 'sheet.shiftRight', ' (mm)')).toHaveValue('0')
      // Entries are printed on the same paper.
      await page.reload()
      await expect(section(page)).toBeVisible()
      const panel = page.getByRole('main').locator('aside').last()
      await choice(panel, 'entries.paper').selectOption('sheet')
      await expect(choice(panel, 'sheet.format')).toHaveValue('paper-a4-32')
    })

    test('an own format', async ({ page }) => {
      await openSection(page)
      await choice(section(page), 'sheet.format').selectOption('own')
      const measure = (key: string) => field(section(page), `sheet.measures.${key}`, key === 'columns' || key === 'rows' ? '' : ' (mm)')
      await expect(measure('page_width')).toHaveValue('210')
      await expect(measure('columns')).not.toHaveAttribute('aria-invalid', 'true')
      await create(page).click()
      await expect(measure('columns')).toHaveAttribute('aria-invalid', 'true')
      await expect(measure('left')).toHaveAttribute('aria-invalid', 'true')
      await lookAt(page, measure('columns'), 'codes-own-format-empty')

      for (const [key, value] of Object.entries({ columns: '3', rows: '8', label_width: '63.5', label_height: '33.9', left: '7', top: '13', pitch_x: '60' })) {
        await measure(key).fill(value)
      }
      await expect(section(page).getByText(text('sheet.errors.overlap'))).toBeVisible()
      await measure('pitch_x').fill('66')
      await expect(section(page).getByText(text('sheet.errors.overlap'))).toHaveCount(0)
      await measure('columns').fill('4')
      await expect(section(page).getByText(text('sheet.errors.tooWide'))).toBeVisible()
      await measure('columns').fill('3')
      await expect(section(page).getByTestId('start-position').getByRole('button')).toHaveCount(24)
      await look(page, 'codes-own-format')
      await expectNoSidewaysScrolling(page)
      const sent = await pdfOf(page, create(page), '/sheet/')
      // An empty distance means that there is no gap.
      expect(sent.sheet).toMatchObject({ format: 'own', own: { columns: 3, rows: 8, label_width: 63.5, pitch_x: 66, pitch_y: 33.9 } })
      await expect(rows(page)).toContainText(counts(0, 24))

      await openSection(page)
      await expect(choice(section(page), 'sheet.format')).toHaveValue('own')
      await expect(measure('label_width')).toHaveValue('63.5')
      await expect(measure('pitch_y')).toHaveValue('')
    })

    test('whoever presses the button sees what is missing', async ({ page }) => {
      await openSection(page)
      await choice(section(page), 'sheet.format').selectOption('own')
      await create(page).click()
      const missing = field(section(page), 'sheet.measures.columns')
      await expect(missing).toHaveAttribute('aria-invalid', 'true')
      // On a phone, the fields are far above the button.
      await expect(missing).toBeInViewport()
    })

    test('tape, with and without a file', async ({ page }) => {
      const saved = files(page)
      await openSection(page)
      await choice(section(page), 'paper').selectOption('tape')
      await expect(choice(section(page), 'sheet.format')).toHaveCount(0)
      const media = section(page).locator('label').filter({ hasText: new RegExp(`^${t('manageCodes.labelMediaTape')}`) }).getByRole('combobox')
      await media.selectOption('tze-24-360')
      await field(section(page), 'labels').fill('3')
      await look(page, 'codes-tape')
      await expectNoSidewaysScrolling(page)
      await create(page).click()
      await expect(status(page, counted('labelBatches.created', 3))).toBeVisible()
      await expect.poll(() => saved.map(({ name }) => name)).toEqual(['openinvento-labels.zip'])
      const codes = await readCodes(await saved[0].content)
      expect(new Set(codes).size).toBe(3)

      await field(section(page), 'labels').fill('1')
      await create(page).click()
      await expect(status(page, counted('labelBatches.created', 1))).toBeVisible()
      await expect.poll(() => saved.map(({ name }) => name)).toEqual(['openinvento-labels.zip', 'openinvento-label.png'])
      const [single] = await readCodes(await saved[1].content)
      expect(codes).not.toContain(single)

      await field(section(page), 'labels').fill('2')
      await section(page).getByRole('button', { name: text('createOnly'), exact: true }).click()
      await expect(status(page, counted('labelBatches.created', 2))).toBeVisible()
      await expect(rows(page)).toHaveCount(3)
      // The newest first.
      await expect(rows(page).first()).toContainText(counts(0, 2))
      expect(saved).toHaveLength(2)
    })

    test('many labels for tape come in parts, and go on after an error', async ({ page }) => {
      test.slow()
      const saved = files(page)
      await openSection(page)
      await choice(section(page), 'paper').selectOption('tape')
      await field(section(page), 'labels').fill('203')
      let requests = 0
      await page.route('**/api/codes/batches/*/sheet/', (route) => {
        requests += 1
        return requests === 2 ? route.abort() : route.continue()
      })
      await create(page).click()
      const alert = section(page).getByRole('alert')
      await expect(alert).toContainText(counted('labelBatches.createdWithoutFile', 203), { timeout: 30_000 })
      await expect(alert).toContainText(text('errors.noAnswer'))
      await expect(section(page).getByText(counted('labelBatches.stopped', 1))).toBeVisible()
      await look(page, 'codes-parts')
      await alert.getByRole('button', { name: text('downloadRest'), exact: true }).click()
      await expect(alert).toHaveCount(0, { timeout: 30_000 })
      await expect.poll(() => saved.map(({ name }) => name)).toEqual(['openinvento-labels-1.zip', 'openinvento-labels-2.zip'])
      const codes = [...await readCodes(await saved[0].content), ...await readCodes(await saved[1].content)]
      expect(new Set(codes).size).toBe(203)
      await expect(rows(page)).toHaveCount(1)
    })

    test('the rest of a batch that is printed again, or all of it on a sheet', async ({ page }) => {
      test.skip(!hasText('assignLabel.switchInventory'), 'the rest is lost on a sheet')
      test.slow()
      const batch = await newBatch(page, inventory, 203)
      const saved = files(page)
      await openSection(page)
      await rowAction(rows(page), 'printAgainFrom').click()
      const dialog = page.getByRole('dialog')
      const submit = dialog.locator('button[type=submit]')
      await choice(dialog, 'paper').selectOption('tape')
      await expect(submit).toHaveText(t('manageCodes.downloadLabels'))
      const cursors: unknown[] = []
      await page.route(`**/api/codes/batches/${batch.uuid}/sheet/`, (route) => {
        cursors.push(route.request().postDataJSON().after ?? null)
        return cursors.length === 2 ? route.fulfill({ status: 502, body: 'Bad gateway' }) : route.continue()
      })
      await submit.click()
      await expect(dialog.getByRole('alert')).toHaveText(text('errors.noAnswer'), { timeout: 30_000 })
      await expect(submit).toHaveText(text('downloadRest'))
      await submit.scrollIntoViewIfNeeded()
      await look(page, 'codes-rest')
      await expectNoSidewaysScrolling(page)
      // A sheet has all of them, so there is no rest.
      await choice(dialog, 'paper').selectOption('sheet')
      await expect(submit).toHaveText(text('createPdf'))
      await choice(dialog, 'paper').selectOption('tape')
      await expect(submit).toHaveText(text('downloadRest'))
      await submit.click()
      await expect(dialog).toHaveCount(0, { timeout: 30_000 })
      await expect.poll(() => saved.map(({ name }) => name)).toEqual(['openinvento-labels-1.zip', 'openinvento-labels-2.zip'])
      expect(cursors).toEqual([null, expect.any(Number), cursors[1]])
      expect(await readCodes(await saved[1].content)).toHaveLength(3)
    })

    test('a failed file keeps the batch, and trying again makes no second one', async ({ page }) => {
      await openSection(page)
      await choice(section(page), 'unit').selectOption('labels')
      await field(section(page), 'labels').fill('4')
      await page.route('**/api/codes/batches/*/sheet/', (route) => route.fulfill({ status: 502, body: 'Bad gateway' }), { times: 1 })
      await create(page).click()
      const alert = section(page).getByRole('alert')
      await expect(alert).toContainText(counted('labelBatches.createdWithoutFile', 4))
      await expect(alert).toContainText(text('errors.noAnswer'))
      await expect(rows(page)).toContainText(counts(0, 4))
      await expectNoSidewaysScrolling(page)
      await alert.scrollIntoViewIfNeeded()
      await look(page, 'codes-failed-file')
      await pdfOf(page, alert.getByRole('button', { name: text('tryAgain'), exact: true }), '/sheet/')
      await expect(alert).toHaveCount(0)
      await expect(status(page, counted('labelBatches.created', 4))).toBeVisible()
      expect(await batchesOf(page, inventory)).toHaveLength(1)
    })

    test('no answer when creating, and too many free labels', async ({ page }) => {
      await openSection(page)
      await choice(section(page), 'unit').selectOption('labels')
      // The server creates them, but its answer is lost. The list shows them.
      await page.route('**/api/codes/batches/', async (route) => {
        if (route.request().method() !== 'POST') return route.fallback()
        await route.fetch()
        await route.abort()
      })
      await create(page).click()
      await expect(section(page).getByRole('alert')).toHaveText(text('errors.createNoAnswer'))
      await expect(rows(page)).toContainText(counts(0, 20))
      await page.unroute('**/api/codes/batches/')

      for (let batch = 0; batch < 4; batch += 1) await newBatch(page, inventory, batch === 3 ? 480 : 500)
      await create(page).click()
      await expect(section(page).getByRole('alert')).toHaveText(t('apiErrors.tooManyLabels', { max: 2000, unassigned: 2000 }))
      expect(await batchesOf(page, inventory)).toHaveLength(5)
    })

    test('print the free codes again', async ({ page }) => {
      const batch = await newBatch(page, inventory, 3, 'For the workshop')
      const codes = await freeCodes(page, batch)
      await assign(page, codes[1], await fixtures.entry('Pliers'))
      await openSection(page)
      await expect(rows(page)).toContainText(counts(1, 3))
      await rowAction(rows(page), 'printAgainFrom').click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toContainText(counted('labelBatches.printHint', 2))
      await look(page, 'codes-print-again')
      await expectNoSidewaysScrolling(page)
      await startAt(dialog, 2).click()
      const sent = await pdfOf(page, dialog.getByRole('button', { name: text('createPdf'), exact: true }), `/api/codes/batches/${batch.uuid}/sheet/`)
      expect(sent.sheet.start).toBe(2)
      await expect(dialog).toHaveCount(0)

      await rowAction(rows(page), 'printAgainFrom').click()
      await choice(dialog, 'paper').selectOption('tape')
      const saved = page.waitForEvent('download')
      await dialog.getByRole('button', { name: t('manageCodes.downloadLabels'), exact: true }).click()
      const printed = await readCodes(readFileSync(await (await saved).path()))
      expect(printed.sort()).toEqual([codes[0], codes[2]].sort())
      await expect(dialog).toHaveCount(0)

      // Once all are on something, there is nothing to print.
      await assign(page, codes[0], await fixtures.entry('Hammer'))
      await assign(page, codes[2], await fixtures.entry('Saw'))
      await openSection(page)
      await expect(rows(page)).toContainText(counts(3, 3))
      await expect(rowAction(rows(page), 'printAgainFrom')).toBeDisabled()
    })

    test('void a batch', async ({ page }) => {
      const batch = await newBatch(page, inventory, 3)
      const codes = await freeCodes(page, batch)
      const pliers = await fixtures.entry('Pliers')
      await assign(page, codes[0], pliers)
      await openSection(page)
      await rowAction(rows(page), 'void.buttonFrom').click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toContainText(counted('labelBatches.void.free', 2))
      await expect(dialog).toContainText(counted('labelBatches.void.assigned', 1))
      await look(page, 'codes-void')
      await dialog.getByRole('button', { name: t('actions.cancel'), exact: true }).click()
      await expect(dialog).toHaveCount(0)
      expect(await batchesOf(page, inventory)).toHaveLength(1)
      await rowAction(rows(page), 'void.buttonFrom').click()
      await dialog.locator('button[type=submit]').click()
      await expect(dialog).toHaveCount(0)
      await expect(section(page).getByText(text('none'))).toBeVisible()

      // The label of the pliers still works, but can't be detached any more.
      await page.goto(`/i/${codes[0]}`)
      await expect(page).toHaveURL(new RegExp(`/app/articles/${pliers}`))
      await expect(page.getByRole('heading', { name: 'Pliers', level: 1 })).toBeVisible()
      await expect(page.locator('[data-label-from-batch]')).toHaveCount(0)
      await page.goto(`/i/${codes[1]}`)
      await expect(page.getByRole('heading', { name: t('scanCode.notFoundTitle') })).toBeVisible()
    })

    test('the labels of entries on a sticker sheet', async ({ page }) => {
      await fixtures.entry('Pliers')
      await fixtures.entry('Säge')
      await page.goto('/app/codemanagement')
      for (const name of ['Pliers', 'Säge']) await page.getByRole('checkbox', { name }).check()
      const panel = page.getByRole('main').locator('aside').last()
      const paper = choice(panel, 'entries.paper')
      await expect(paper).toHaveValue('grid')
      const grid = panel.locator('label').filter({ hasText: new RegExp(`^${t('manageCodes.paperSize')}`) })
      await expect(grid).toBeVisible()
      await paper.selectOption('sheet')
      await expect(grid).toHaveCount(0)
      await choice(panel, 'sheet.format').selectOption('herma-10108')
      await startAt(panel, 5).click()
      await field(panel, 'sheet.shiftRight', ' (mm)').fill('0.5')
      await paper.scrollIntoViewIfNeeded()
      await look(page, 'codes-entries-on-sheet')
      await expectNoSidewaysScrolling(page)
      const print = panel.getByRole('button', { name: t('manageCodes.print'), exact: true })
      // The same address says first which names can't be printed.
      const pdf = () => page.waitForResponse((response) =>
        response.url().endsWith('/api/codes/pdf/') && response.headers()['content-type'] === 'application/pdf')
      const answer = pdf()
      await print.click()
      const response = await answer
      expect(response.status()).toBe(200)
      const sent = response.request().postDataJSON()
      expect(sent.uuids).toHaveLength(2)
      expect(sent).toMatchObject({ code_type: 'qr', name: true, sheet: { format: 'herma-10108', start: 5, shift_right: 0.5, shift_down: 0 } })
      // They have codes now, which the list shows.
      const [pliers] = await call(page, 'GET', `/api/entries/?ids=${sent.uuids[0]}`)
      expect(pliers.label_code).toBeTruthy()
      await expect(page.getByText(shown(pliers.label_code))).toBeVisible()

      await field(panel, 'sheet.start').fill('25')
      await expect(panel.getByText(text('sheet.errors.range', { min: 1, max: 24 }))).toBeVisible()
      await paper.selectOption('grid')
      const plain = pdf()
      await print.click()
      expect((await plain).request().postDataJSON()).not.toHaveProperty('sheet')
    })
  })
}

test('batches belong to one inventory', async ({ page }) => {
  const other = await newInventory(page, `Other labels ${Date.now()}`)
  try {
    const batches: Batch[] = [await newBatch(page, inventory, 2, 'Mine'), await newBatch(page, other, 3, 'Theirs')]
    expect(batches.map(({ unassigned }) => unassigned)).toEqual([2, 3])
    await openSection(page)
    await expect(rows(page)).toHaveCount(1)
    await expect(rows(page)).toContainText('Mine')
    await button(page, 'manageCodes.scan').click()
    await expect(section(page)).toHaveCount(0)
  } finally {
    await deleteInventory(page, other)
  }
})
