import { spawn, type ChildProcess } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { backendDirectory, has, hasText, outputDirectory, python, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, entryActions, expectFitsOnBoth, look } from './helpers.ts'
import { assign, counted, freeCodes, newBatch, readCodes, screens } from './labels.ts'
import { openAsMember } from './members.ts'

test.skip(!has('modules/label_printers/index.ts'), 'no label printers')
// The printers are set up in the inventory settings, behind a button of the page with the jobs.
const settingsPage = has('modules/label_printers/PrinterSettingsPage.tsx')
const toSettings = (page: Page) => page.getByRole('main').getByRole('link', { name: t('labelPrinters.toSettings'), exact: true })
// The queue is looked at every 2 seconds, and a printer is watched for 4 more after a job.
test.slow()

const administration = '/api/label-printers/administration/printers/'
const text = (key: string, values?: Record<string, string | number>) => t(`labelPrinters.${key}`, values)
const sent = text('states.sent', { printer: 'Taper' })

/** The printer of the backend tests, which turns the commands into pictures again. */
const folder = path.resolve(outputDirectory, 'printer')
let fake: ChildProcess

const printed = (): number => existsSync(`${folder}/printed.json`) ? JSON.parse(readFileSync(`${folder}/printed.json`, 'utf8')).labels : 0

async function printerSays(state: object) {
  // Renamed, so the printer never reads half a file. It looks at it five times a second.
  writeFileSync(`${folder}/new.json`, JSON.stringify(state))
  renameSync(`${folder}/new.json`, `${folder}/state.json`)
  await new Promise((resolve) => setTimeout(resolve, 500))
}

const ready = { width_mm: 36, error_1: 0, error_2: 0, tells: true, hangs_up_after: null }

async function setModule(page: Page, enabled: boolean) {
  const { enabled_modules: modules } = await call(page, 'GET', '/api/instance-settings/')
  const others = modules.filter((name: string) => name !== 'label_printers')
  await call(page, 'PATCH', '/api/instance-settings/', { enabled_modules: enabled ? [...others, 'label_printers'] : others })
}

let fixtures: Fixtures

test.beforeAll(() => {
  rmSync(folder, { recursive: true, force: true })
  mkdirSync(folder, { recursive: true })
  fake = spawn(python, [
    path.join(backendDirectory, 'modules/label_printers/tests/fake_printer.py'),
    process.env.E2E_PRINTER_PORT ?? '', process.env.E2E_PRINTER_STATE_PORT ?? '', folder,
  ], { stdio: 'inherit' })
})
test.afterAll(() => { fake?.kill() })

test.beforeEach(async ({ page }) => {
  await printerSays(ready)
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  await setModule(page, true)
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test.afterEach(async ({ page }) => {
  for (const { uuid } of (await call(page, 'GET', administration)).printers) await call(page, 'DELETE', `${administration}${uuid}/`)
  await fixtures.remove()
  await setModule(page, false)
})

const newPrinter = (page: Page, values: object = {}) => call(page, 'POST', administration, {
  name: 'Taper', host: '127.0.0.1', media: 'tze-36-360', inventories: [fixtures.inventory], ...values,
})

/** Boxes need a place. */
const newBox = async (name: string) =>
  fixtures.entry(name, { type: 'box', parent: await fixtures.entry(`Place of ${name}`, { type: 'area' }) })

/** Whether a printed label is the one that the download gives, dot by dot. */
async function expectSameAsDownload(page: Page, entry: string, number: number, options: object) {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const download = await page.request.post('/api/codes/label-printer/', {
    data: { uuids: [entry], ...options }, headers: { 'X-CSRFToken': token, Referer: page.url() },
  })
  expect(download.ok()).toBe(true)
  const pictures = [await download.body(), readFileSync(`${folder}/${String(number).padStart(3, '0')}.png`)]
  const dots = await page.evaluate((sources) => Promise.all(sources.map(async (source) => {
    const image = new Image()
    image.src = `data:image/png;base64,${source}`
    await image.decode()
    const canvas = Object.assign(document.createElement('canvas'), { width: image.width, height: image.height })
    const context = canvas.getContext('2d')
    if (!context) throw new Error('No canvas')
    context.drawImage(image, 0, 0)
    const { data } = context.getImageData(0, 0, image.width, image.height)
    let black = ''
    for (let index = 0; index < data.length; index += 4) black += data[index] < 128 ? '1' : '0'
    return `${image.width}x${image.height}:${black}`
  })), pictures.map((picture) => picture.toString('base64')))
  expect(dots[0] === dots[1], 'the printed label is the downloaded one').toBe(true)
}

test('an administrator sets up a printer and prints a test label', async ({ page }) => {
  await page.goto('/app/label-printers')
  await expect(page.getByText(text('noJobs'))).toBeVisible()
  if (settingsPage) {
    await look(page, 'settings-place-label-printers')
    await toSettings(page).click()
  }
  await button(page, 'labelPrinters.setup.add').click()
  await page.getByLabel(text('setup.name'), { exact: true }).fill('Taper')
  await page.getByLabel(text('setup.host')).fill('8.8.8.8')
  await button(page, 'labelPrinters.setup.save').click()
  await expect(page.getByText(text('errors.printer_address_refused'))).toBeVisible()
  await page.getByLabel(text('setup.host')).fill('127.0.0.1')
  await expectFitsOnBoth(page)
  await button(page, 'labelPrinters.setup.save').click()

  const card = page.getByTestId('printer')
  await expect(card.getByRole('heading', { name: 'Taper (36 mm)' })).toBeVisible()
  await look(page, 'settings-place-printer-setup')
  await button(page, 'labelPrinters.setup.look').click()
  await expect(card.getByText(text('setup.ready', { width: 36 }))).toBeVisible()
  await printerSays({ width_mm: 24 })
  await button(page, 'labelPrinters.setup.look').click()
  await expect(card.getByText(text('problems.wrong_width', { loaded: 24, needed: 36 }))).toBeVisible()
  await printerSays({ width_mm: 36, tells: false })
  await button(page, 'labelPrinters.setup.look').click()
  await expect(card.getByText(text('setup.noState'))).toBeVisible()
  await printerSays(ready)

  const before = printed()
  await button(page, 'labelPrinters.setup.test').click()
  await expect(card.getByText(sent)).toBeVisible({ timeout: 15_000 })
  expect(printed()).toBe(before + 1)
  await expectFitsOnBoth(page)

  await button(page, 'labelPrinters.setup.edit').click()
  await page.getByLabel(text('setup.tape')).selectOption({ label: text('setup.tapeWidth', { width: 12 }) })
  await button(page, 'labelPrinters.setup.save').click()
  await expect(card.getByRole('heading', { name: 'Taper (12 mm)' })).toBeVisible()
  await button(page, 'labelPrinters.setup.delete').click()
  const question = page.getByRole('alertdialog')
  // The question of the app, with a title. Older checkouts ask in the card itself.
  if (hasText('labelPrinters.setup.deleteQuestion.title')) {
    await expect(question.getByRole('heading', { name: text('setup.deleteQuestion.title'), exact: true })).toBeVisible()
    await expect(question).toContainText(text('setup.deleteQuestion.text', { name: 'Taper' }))
    await look(page, 'question-delete-printer')
    await question.getByRole('button', { name: t('actions.cancel'), exact: true }).click()
    await expect(question).toHaveCount(0)
    await expect(card).toBeVisible()
    await button(page, 'labelPrinters.setup.delete').click()
  }
  await question.getByRole('button', { name: text('setup.delete') }).click()
  await expect(card).toHaveCount(0)
})

test('without a printer nothing changes on the other pages', async ({ page }) => {
  const box = await newBox('Box without a printer')
  const loaded = page.waitForResponse((response) => response.url().includes('/api/label-printers/printers/'))
  await page.goto(`/app/boxes/${box}`)
  await expect(page.getByRole('heading', { name: 'Box without a printer' })).toBeVisible()
  // The label can still be downloaded. Only its dialog asks for the printers.
  await button(page, 'entryActions.printLabel').click()
  await loaded
  await expect(page.getByRole('dialog').getByRole('checkbox', { name: t('manageCodes.printName') })).toBeVisible()
  await expect(page.getByRole('dialog').getByRole('option', { name: text('onlyDownload') })).toHaveCount(0)
})

test('a label is printed on the page of an entry', async ({ page }) => {
  await newPrinter(page)
  const article = await fixtures.entry('Cordless drill Ä')
  await page.goto(`/app/articles/${article}`)
  await button(page, 'entryActions.printLabel').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('img').first()).toBeVisible()
  await dialog.getByLabel(t('manageCodes.printName')).check()
  await dialog.getByLabel(text('copies')).selectOption('2')
  await expectFitsOnBoth(page)
  const before = printed()
  await dialog.getByRole('button', { name: text('printOn', { printer: 'Taper' }), exact: true }).click()
  await expect(dialog.getByText(sent)).toBeVisible({ timeout: 15_000 })
  expect(printed()).toBe(before + 2)
  await expectSameAsDownload(page, article, before + 1, { layout: 'large', name: true })
  await expectSameAsDownload(page, article, before + 2, { layout: 'large', name: true })

  // The next time, the same is chosen already.
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await button(page, 'entryActions.printLabel').click()
  await expect(dialog.getByLabel(t('manageCodes.printName'))).toBeChecked()
})

test('the dialog is on the pages of areas, shelves and boxes too', async ({ page }) => {
  await newPrinter(page)
  const area = await fixtures.entry('Printing area', { type: 'area' })
  const shelf = await fixtures.entry('Printing shelf', { type: 'shelf', parent: area })
  const box = await fixtures.entry('Printing box', { type: 'box', parent: shelf })
  for (const url of [`areas/${area}`, `shelves/${shelf}`, `boxes/${box}`]) {
    await page.goto(`/app/${url}`)
    await button(page, 'entryActions.printLabel').click()
    await expect(button(page, 'labelPrinters.printOn', { printer: 'Taper' })).toBeVisible()
    await expectFitsOnBoth(page)
  }
})

test('the contents of a box are printed from their dialog, with the tape of the printer', async ({ page }) => {
  test.skip(!hasText('printContents.outputs.tape'), 'no contents on tape')
  await newPrinter(page, { media: 'tze-24-360' })
  await printerSays({ width_mm: 24 })
  const box = await newBox('Printed camping box')
  for (const name of ['Tent', 'Stove', 'Säge Ä']) await fixtures.entry(name, { parent: box })
  await page.goto(`/app/boxes/${box}`)
  // What is chosen for the label of the box itself stays as it is.
  const dialog = page.getByRole('dialog')
  const printLabel = dialog.getByRole('button', { name: text('printOn', { printer: 'Taper' }), exact: true })
  await button(page, 'entryActions.printLabel').click()
  const narrow = dialog.getByRole('radio', { name: t('manageCodes.labelLayouts.narrow.name') })
  await narrow.check()
  await printLabel.click()
  await expect(dialog.getByText(sent)).toBeVisible({ timeout: 15_000 })
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)

  const choice = (name: string) => dialog.locator('label').filter({ hasText: new RegExp(`^${name}`) }).getByRole('combobox')
  await button(page, 'printContents.action').click()
  await expect(button(page, 'labelPrinters.printOn', { printer: 'Taper' })).toHaveCount(0)
  await choice(t('manageCodes.output')).selectOption('tape')
  await expect(button(page, 'labelPrinters.printOn', { printer: 'Taper' })).toBeVisible()
  await expect(choice(t('manageCodes.labelMediaTape'))).toHaveCount(0)
  await choice(text('printer')).selectOption({ label: text('onlyDownload') })
  await expect(choice(t('manageCodes.labelMediaTape'))).toBeVisible()
  await choice(text('printer')).selectOption({ label: 'Taper (24 mm)' })
  await expect(choice(t('manageCodes.labelMediaTape'))).toHaveCount(0)
  await look(page, 'print-contents-printer')
  await expectFitsOnBoth(page)

  const before = printed()
  await button(page, 'labelPrinters.printOn', { printer: 'Taper' }).click()
  await expect(dialog.getByText(sent)).toBeVisible({ timeout: 15_000 })
  expect(printed()).toBe(before + 1)
  const options = { media: 'tze-24-360', layout: 'large', name: true }
  await expectSameAsDownload(page, box, before + 1, { ...options, contents: true })
  await expectFitsOnBoth(page)
  await dialog.getByRole('button', { name: t('actions.cancel'), exact: true }).click()

  await button(page, 'entryActions.printLabel').click()
  await expect(narrow).toBeChecked()
  await expect(dialog.getByLabel(t('manageCodes.printName'))).not.toBeChecked()
})

async function chooseOnCodesPage(page: Page, names: string[]) {
  await page.goto('/app/codemanagement')
  for (const name of names) await page.getByRole('checkbox', { name }).check()
  await page.getByLabel(t('manageCodes.output')).selectOption('tape')
}

test('selected entries are printed on the codes page, with the tape of the printer', async ({ page }) => {
  await newPrinter(page, { media: 'tze-24-360' })
  await printerSays({ width_mm: 24 })
  const first = await fixtures.entry('Printed first')
  await fixtures.entry('Printed second')
  await chooseOnCodesPage(page, ['Printed first', 'Printed second'])

  // The printer decides the label size: while one is chosen, the page shows its tape, also after somebody chose
  // another one. Without a printer the choice is free.
  // The text of these labels has the choices in it, so an exact name finds nothing.
  const choice = (name: string) => page.locator('label').filter({ hasText: new RegExp(`^${name}`) }).getByRole('combobox')
  const tape = choice(t('manageCodes.labelMedia'))
  const printer = choice(text('printer'))
  await expect(button(page, 'labelPrinters.printOn', { printer: 'Taper' })).toBeVisible()
  await expect(tape).toHaveValue('tze-24-360')
  await tape.selectOption('tze-12-360')
  await expect(tape).toHaveValue('tze-24-360')
  await printer.selectOption({ label: text('onlyDownload') })
  await tape.selectOption('tze-12-360')
  await expect(tape).toHaveValue('tze-12-360')
  await printer.selectOption({ label: 'Taper (24 mm)' })
  await expect(tape).toHaveValue('tze-24-360')
  await page.getByRole('radio', { name: t('manageCodes.labelLayouts.narrow.name') }).check()
  await expectFitsOnBoth(page)

  const before = printed()
  await button(page, 'labelPrinters.printOn', { printer: 'Taper' }).click()
  await expect(page.getByText(sent)).toBeVisible({ timeout: 15_000 })
  expect(printed()).toBe(before + 2)
  await expectSameAsDownload(page, first, before + 1, { media: 'tze-24-360', layout: 'narrow' })

  await page.goto('/app/label-printers')
  const job = page.getByTestId('print-job').first()
  await expect(job.getByText(sent)).toBeVisible()
  await expectFitsOnBoth(page)
})

for (const { name: screen, viewport } of screens) {
  test(`the free codes of a batch are printed, with the tape of the printer (${screen})`, async ({ page }) => {
    test.skip(!has('modules/label_printers/BatchPrint.tsx'), 'no labels in advance')
    await page.setViewportSize(viewport)
    await newPrinter(page, { media: 'tze-24-360' })
    await printerSays({ width_mm: 24 })
    const batch = await newBatch(page, fixtures.inventory, 3, 'For the printer')
    try {
      const codes = await freeCodes(page, batch)
      await assign(page, codes[1], await fixtures.entry('Labelled in advance'))
      await page.goto('/app/codemanagement')
      const section = page.getByTestId('labels-in-advance')
      await section.getByRole('button', { name: t('labelBatches.title'), exact: true }).click()
      await section.getByTestId('label-batch').filter({ hasText: 'For the printer' }).getByRole('button').first().click()
      const dialog = page.getByRole('dialog')
      const choice = (name: string) => dialog.locator('label').filter({ hasText: new RegExp(`^${name}`) }).getByRole('combobox')
      const print = dialog.getByRole('button', { name: text('printOn', { printer: 'Taper' }), exact: true })
      await expect(dialog).toContainText(counted('labelBatches.printHint', 2))
      // The printer only has tape.
      await expect(print).toHaveCount(0)
      await choice(t('labelBatches.paper')).selectOption('tape')
      await expect(print).toBeVisible()
      await expect(choice(t('manageCodes.labelMediaTape'))).toHaveCount(0)
      await choice(text('printer')).selectOption({ label: text('onlyDownload') })
      await expect(choice(t('manageCodes.labelMediaTape'))).toBeVisible()
      await choice(text('printer')).selectOption({ label: 'Taper (24 mm)' })
      await look(page, `batch-printer-${screen}`)
      await expectFitsOnBoth(page)
      await page.setViewportSize(viewport)

      const before = printed()
      await print.click()
      await expect(dialog.getByText(sent)).toBeVisible({ timeout: 15_000 })
      expect(printed()).toBe(before + 2)
      const labels = []
      for (const number of [before + 1, before + 2]) labels.push(...await readCodes(readFileSync(`${folder}/${String(number).padStart(3, '0')}.png`)))
      expect(labels.sort()).toEqual([codes[0], codes[2]].sort())
      // Another click would print every code twice.
      await expect(print).toBeDisabled()
    } finally {
      await call(page, 'DELETE', `/api/codes/batches/${batch.uuid}/`)
    }
  })
}

test('wrong tape stops the job, and trying again prints it once', async ({ page }) => {
  await newPrinter(page)
  await printerSays({ width_mm: 24 })
  const box = await newBox('Box for the wrong tape')
  await page.goto(`/app/boxes/${box}`)
  await button(page, 'entryActions.printLabel').click()
  const dialog = page.getByRole('dialog')
  const before = printed()
  await dialog.getByRole('button', { name: text('printOn', { printer: 'Taper' }), exact: true }).click()
  await expect(dialog.getByText(text('problems.wrong_width', { loaded: 24, needed: 36 }))).toBeVisible({ timeout: 15_000 })
  expect(printed()).toBe(before)
  await printerSays(ready)
  await dialog.getByRole('button', { name: text('tryAgain') }).click()
  await expect(dialog.getByText(sent)).toBeVisible({ timeout: 15_000 })
  expect(printed()).toBe(before + 1)
})

test('a request without an answer is sent again and prints once', async ({ page }) => {
  await newPrinter(page)
  const box = await newBox('Box in a dead spot')
  await page.goto(`/app/boxes/${box}`)
  await button(page, 'entryActions.printLabel').click()
  const dialog = page.getByRole('dialog')
  const print = dialog.getByRole('button', { name: text('printOn', { printer: 'Taper' }), exact: true })
  const before = printed()
  // The server gets the request, but its answer is lost.
  await page.route('**/api/label-printers/jobs/', async (route) => { await route.fetch(); await route.abort() }, { times: 1 })
  await print.click()
  await expect(dialog.getByText(text('errors.no_answer'))).toBeVisible()
  await print.click()
  await expect(dialog.getByText(sent)).toBeVisible({ timeout: 15_000 })
  await page.waitForTimeout(3000)
  expect(printed()).toBe(before + 1)
})

test('after a broken connection, only the missing labels are printed again', async ({ page }) => {
  await newPrinter(page)
  const names = ['Cable drum', 'Drum of cable', 'Zipper box'].map((name) => `${name} e2e`)
  for (const name of names) await fixtures.entry(name)
  const before = printed()
  await printerSays({ hangs_up_after: before + 1 })
  await chooseOnCodesPage(page, names)
  await button(page, 'labelPrinters.printOn', { printer: 'Taper' }).click()
  await expect(page.getByText(text('states.unclear'))).toBeVisible({ timeout: 15_000 })
  expect(printed()).toBe(before + 1)
  await printerSays(ready)

  await page.getByRole('link', { name: text('chooseMissing') }).click()
  const job = page.getByTestId('print-job').first()
  await job.getByRole('button', { name: text('printAgain') }).click()
  const boxes = job.getByRole('checkbox')
  await expect(boxes).toHaveCount(3)
  // How many the printer got is only a hint. The person looked: the first one came out.
  await boxes.nth(0).uncheck()
  await boxes.nth(1).check()
  await boxes.nth(2).check()
  await expectFitsOnBoth(page)
  await job.getByRole('button', { name: text('printCount_other', { count: 2 }) }).click()
  await expect(page.getByTestId('print-job')).toHaveCount(2)
  await expect(page.getByTestId('print-job').first().getByText(sent)).toBeVisible({ timeout: 15_000 })
  expect(printed()).toBe(before + 3)
})

test('a waiting job can be cancelled', async ({ page }) => {
  await newPrinter(page, { host: 'nowhere.invalid' })
  const box = await newBox('Box that waits')
  await page.goto(`/app/boxes/${box}`)
  await button(page, 'entryActions.printLabel').click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: text('printOn', { printer: 'Taper' }), exact: true }).click()
  await expect(dialog.getByText(text('states.retrying'))).toBeVisible({ timeout: 15_000 })
  await dialog.getByRole('button', { name: text('cancel') }).click()
  await expect(dialog.getByText(text('states.cancelled'))).toBeVisible()
})

test('printing needs the role to edit, and only Admins see the jobs of others', async ({ page, browser }) => {
  test.skip(!has('src/hooks/use-can.ts'), 'no roles')
  await newPrinter(page)
  const article = await fixtures.entry('Shared drill')
  const name = `printing-${Date.now()}`
  const member = await openAsMember(browser, page, name, 'borrower')
  const uuid = (await call(page, 'GET', `/api/inventories/${fixtures.inventory}/members/`)).members
    .find((other: { username: string }) => other.username === name).uuid
  await call(page, 'POST', '/api/label-printers/jobs/', {
    uuid: crypto.randomUUID(), inventory: fixtures.inventory, uuids: [article],
    printer: (await call(page, 'GET', `/api/label-printers/printers/?inventory=${fixtures.inventory}`)).printers[0].uuid,
  })
  const pageLink = member.getByRole('link', { name: t('modules.label_printers.name') })
  await member.goto(`/app/articles/${article}`)
  await expect(member.getByRole('heading', { name: 'Shared drill', level: 1 })).toBeVisible()
  await expect(entryActions(member)).toHaveCount(0)

  await call(page, 'PATCH', `/api/inventories/${fixtures.inventory}/members/${uuid}/`, { role: 'editor' })
  await member.setViewportSize({ width: 1280, height: 900 })
  await member.reload()
  await expect(pageLink).toBeVisible()
  await button(member, 'entryActions.printLabel').click()
  const dialog = member.getByRole('dialog')
  await dialog.getByRole('button', { name: text('printOn', { printer: 'Taper' }), exact: true }).click()
  await expect(dialog.getByText(sent)).toBeVisible({ timeout: 30_000 })
  await member.goto('/app/label-printers')
  await expect(member.getByTestId('print-job')).toHaveCount(1)
  if (settingsPage) {
    // Whoever isn't an instance administrator reads which printers there are.
    await toSettings(member).click()
    await expect(member.getByText(text('setup.byAdministrators'))).toBeVisible()
    await expect(member.getByRole('main').getByRole('listitem').filter({ hasText: 'Taper' })).toBeVisible()
    await look(member, 'settings-place-printers-member')
    await expectFitsOnBoth(member)
  }
  await expect(button(member, 'labelPrinters.setup.add')).toHaveCount(0)
  await page.goto('/app/label-printers')
  await expect(page.getByTestId('print-job')).toHaveCount(2)
  await expect(page.getByTestId('print-job').filter({ hasText: name }).locator('[data-slot=avatar]')).toBeVisible()

  await call(page, 'DELETE', `/api/inventories/${fixtures.inventory}/members/${uuid}/`)
  await member.context().close()
})
