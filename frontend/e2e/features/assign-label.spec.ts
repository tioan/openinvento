import { expect, test, type Locator, type Page } from '@playwright/test'
import { has, hasText, t } from '../support.ts'
import { call, Fixtures } from './api.ts'
import { show, useDrawnCamera } from './camera.ts'
import { answerQuestions, button, expectNoSidewaysScrolling, look } from './helpers.ts'
import { answerOf, assign, batchesOf, deleteInventory, freeCodes, lookAt, newBatch, newInventory, screens, selectInventory, shown, type Batch } from './labels.ts'
import { addMember, signInAs, type Role } from './members.ts'

test.skip(!has('src/routes/inventory/assign-label-page.tsx'), 'no labels in advance')

const text = (key: string, values?: Record<string, string | number>) => t(`assignLabel.${key}`, values)

let inventory: string
let fixtures: Fixtures
let batch: Batch
let codes: string[]
let cellar: string

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  inventory = await newInventory(page, `Assigning ${Date.now()}`)
  await selectInventory(page, inventory)
  fixtures = new Fixtures(page, inventory)
  cellar = await fixtures.entry('Cellar', { type: 'area' })
  batch = await newBatch(page, inventory, 5)
  codes = await freeCodes(page, batch)
})
test.afterEach(({ page }) => deleteInventory(page, inventory))

type Entry = { uuid: string; name: string; type: string; parent: string | null; label_code: string | null; identifier: string }
const entry = (page: Page, uuid: string): Promise<Entry> => call(page, 'GET', `/api/entries/${uuid}/`)
/** The entry that a code belongs to now. */
async function entryOf(page: Page, code: string): Promise<Entry> {
  const { matches: [match] } = await call(page, 'POST', '/api/codes/lookup/', { label_code: code })
  return entry(page, match.uuid)
}

const free = (page: Page, code: string) => page.locator(`[data-free-label="${code}"]`)
const assigned = (page: Page, code: string) => page.locator(`[data-assigned-label="${code}"]`)
const choice = (page: Page, uuid: string) => page.locator(`button[data-entry="${uuid}"]`)
const scannerField = (page: Page) => page.getByRole('textbox', { name: t('barcodeInput.label') })
/** Links that look like buttons have the role of one. */
const newArticle = (page: Page) => button(page, 'assignLabel.new.article')
const kept = (page: Page, place: string) => page.getByText(t('scanActions.kept.move', { place }), { exact: true })

/** Like a barcode scanner, which types and presses Enter. */
async function type(page: Page, code: string) {
  await expect(scannerField(page)).toBeFocused()
  await page.keyboard.type(code)
  await page.keyboard.press('Enter')
}

async function openExternal(page: Page) {
  await page.goto('/app/codemanagement')
  await button(page, 'manageCodes.useExternalBarcodeScanner').click()
}

async function confirm(page: Page, uuid: string, code: string, name: string) {
  await choice(page, uuid).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText(text('confirm', { code: shown(code), name }))
  await dialog.getByRole('button', { name: text('assign'), exact: true }).click()
}

async function saveArticle(page: Page, name: string) {
  await page.locator('input[name=name]').fill(name)
  await page.locator('button[form=article-create-form]').click()
}

const select = (root: Locator, name: string) => root.locator(`select[name=${name}]`)

for (const { name: screen, viewport } of screens) {
  test.describe(screen, () => {
    test.use({ viewport })

    test('one label after another with a hand scanner', async ({ page }) => {
      await openExternal(page)
      await type(page, codes[0])
      await expect(free(page, codes[0])).toBeVisible()
      await expect(page.getByRole('heading', { name: text('title'), level: 1 })).toBeVisible()
      await expect(page.getByText(shown(codes[0])).first()).toBeVisible()
      // The page is below "QR & Barcodes" and leads back to it.
      if (hasText('collected.clearQuestion.title')) {
        await expect(page.getByRole('main').getByRole('link', { name: t('manageCodes.title'), exact: true })).toHaveAttribute('href', '/app/codemanagement')
      }
      await look(page, 'assign-free')
      await expectNoSidewaysScrolling(page)

      await newArticle(page).click()
      await expect(page.locator(`[data-new-label="${codes[0]}"]`)).toBeVisible()
      await look(page, 'assign-new-article')
      await expectNoSidewaysScrolling(page)
      await saveArticle(page, 'Torque wrench')
      await expect(assigned(page, codes[0])).toContainText(text('done', { code: shown(codes[0]), name: 'Torque wrench' }))
      await look(page, 'assign-done')
      expect(await entryOf(page, codes[0])).toMatchObject({ name: 'Torque wrench', type: 'article' })

      // The scanner comes back the way it was, not with the camera.
      await button(page, 'assignLabel.next').click()
      await type(page, codes[1])
      await expect(free(page, codes[1])).toBeVisible()
      await newArticle(page).click()
      await saveArticle(page, 'Hex keys')
      await expect(assigned(page, codes[1])).toBeVisible()
      await button(page, 'assignLabel.next').click()
      // By now, the first one is a label like any other.
      await type(page, codes[0])
      await expect(page.locator('[data-slot=sheet-content]')).toContainText('Torque wrench')
    })

    test('with the camera, for something that is there already', async ({ page }) => {
      await useDrawnCamera(page)
      const lamp = await fixtures.entry('Lamp', { parent: cellar })
      const labelled = await fixtures.entry('Ladder', { parent: cellar })
      await assign(page, codes[4], labelled)
      await page.goto('/app/codemanagement')
      await button(page, 'manageCodes.scan').click()
      await expect(page.getByText(t('scanner.description'))).toBeVisible()
      await show(page, { identifier: `${new URL(page.url()).origin}/i/${codes[0]}` })
      await expect(free(page, codes[0])).toBeVisible()
      await expect(choice(page, cellar)).toBeVisible()
      await expect(choice(page, labelled)).toHaveCount(0)
      // The list says where things are, because names can be there twice.
      await expect(choice(page, lamp)).toContainText('Cellar')
      await choice(page, lamp).click()
      await look(page, 'assign-confirm')
      await page.getByRole('dialog').getByRole('button', { name: t('actions.cancel'), exact: true }).click()
      await expect(page.getByRole('dialog')).toHaveCount(0)
      expect((await entry(page, lamp)).label_code).toBeNull()
      await confirm(page, lamp, codes[0], 'Lamp')
      await expect(assigned(page, codes[0])).toBeVisible()
      expect((await entry(page, lamp)).label_code).toBe(codes[0])

      await show(page, null)
      await button(page, 'assignLabel.next').click()
      await expect(page.getByText(t('scanner.description'))).toBeVisible()
      await show(page, { identifier: codes[1] })
      await expect(free(page, codes[1])).toBeVisible()
      await expect(choice(page, lamp)).toHaveCount(0)
    })

    test('the camera of the phone opens the address, for a new area, shelf and box', async ({ page }) => {
      const dialog = page.getByRole('dialog')
      const start = async (code: string, kind: string) => {
        await page.goto(`/i/${code}`)
        await expect(page).toHaveURL(new RegExp(`/app/assign-label/${code}$`))
        await button(page, `assignLabel.new.${kind}`).click()
        await expect(dialog.locator(`[data-new-label="${code}"]`)).toBeVisible()
        await expectNoSidewaysScrolling(page)
      }
      const save = async (code: string, name: string) => {
        await dialog.locator('input[name=name]').fill(name)
        await dialog.locator('button[type=submit]').click()
        await expect(assigned(page, code)).toContainText(name)
        await expect(dialog).toHaveCount(0)
      }
      await start(codes[0], 'area')
      await save(codes[0], 'Attic')
      const attic = await entryOf(page, codes[0])
      expect(attic).toMatchObject({ name: 'Attic', type: 'area', parent: null })

      await start(codes[1], 'shelf')
      await select(dialog, 'area').selectOption(attic.uuid)
      await save(codes[1], 'Tall shelf')
      const shelf = await entryOf(page, codes[1])
      expect(shelf).toMatchObject({ type: 'shelf', parent: attic.uuid })

      await start(codes[2], 'box')
      // Nothing is saved without a place.
      await dialog.locator('input[name=name]').fill('Red box')
      await dialog.locator('button[type=submit]').click()
      await expect(dialog).toBeVisible()
      await select(dialog, 'area').selectOption(attic.uuid)
      await select(dialog, 'shelf').selectOption(shelf.uuid)
      await look(page, 'assign-new-box')
      await save(codes[2], 'Red box')
      expect(await entryOf(page, codes[2])).toMatchObject({ type: 'box', parent: shelf.uuid })
      await button(page, 'assignLabel.open').click()
      await expect(page.getByRole('heading', { name: 'Red box', level: 1 })).toBeVisible()
      await expect(page.locator(`[data-label-from-batch="${codes[2]}"]`)).toBeVisible()
      await look(page, 'assign-box-page')
    })

    test('everything goes into a box, also what is new', async ({ page }) => {
      const box = await entry(page, await fixtures.entry('Camping box', { type: 'box', parent: cellar }))
      await openExternal(page)
      await type(page, box.identifier)
      await page.locator('[data-slot=sheet-content]').getByRole('button', { name: t('scanActions.putIn'), exact: true }).click()
      await expect(kept(page, box.name)).toBeVisible()
      await type(page, codes[0])
      await expect(page.locator(`[data-place="${box.uuid}"]`)).toBeVisible()
      // Shelves and areas don't fit into a box.
      await expect(button(page, 'assignLabel.new.box')).toBeVisible()
      await expect(button(page, 'assignLabel.new.shelf')).toHaveCount(0)
      await expect(button(page, 'assignLabel.new.area')).toHaveCount(0)
      await look(page, 'assign-place-kept')
      await newArticle(page).click()
      await saveArticle(page, 'Tent')
      await expect(assigned(page, codes[0])).toContainText(text('nextGoesInto', { place: box.name }))
      expect(await entryOf(page, codes[0])).toMatchObject({ name: 'Tent', parent: box.uuid })

      // It survives a reload, and the scanner still puts things into the box.
      await page.reload()
      await expect(assigned(page, codes[0])).toContainText(text('nextGoesInto', { place: box.name }))
      await button(page, 'assignLabel.next').click()
      await expect(kept(page, box.name)).toBeVisible()
      await type(page, codes[1])
      await button(page, 'assignLabel.new.box').click()
      const dialog = page.getByRole('dialog')
      await expect(select(dialog, 'parent_box')).toHaveValue(box.uuid)
      await dialog.locator('input[name=name]').fill('Cutlery')
      await dialog.locator('button[type=submit]').click()
      await expect(assigned(page, codes[1])).toBeVisible()
      expect(await entryOf(page, codes[1])).toMatchObject({ name: 'Cutlery', parent: box.uuid })

      await button(page, 'assignLabel.next').click()
      await type(page, codes[2])
      await button(page, 'assignLabel.otherPlace').click()
      await expect(page.locator('[data-place]')).toHaveCount(0)
      await expect(button(page, 'assignLabel.new.area')).toBeVisible()
      await expect(page).toHaveURL(new RegExp(`/app/assign-label/${codes[2]}\\?scanner=external$`))
    })

    test('go on without the label', async ({ page }) => {
      await page.goto(`/app/assign-label/${codes[0]}`)
      await newArticle(page).click()
      await button(page, 'assignLabel.without').click()
      await expect(page.locator('[data-new-label]')).toHaveCount(0)
      await page.goBack()
      await expect(free(page, codes[0])).toBeVisible()
      await button(page, 'assignLabel.new.area').click()
      const dialog = page.getByRole('dialog')
      await dialog.getByRole('button', { name: text('without'), exact: true }).click()
      await expect(dialog.locator('[data-new-label]')).toHaveCount(0)
      await dialog.locator('input[name=name]').fill('Shed')
      await dialog.locator('button[type=submit]').click()
      await expect(page).toHaveURL(/\/app\/areas\/[0-9a-f-]+$/)
      await expect(page.getByRole('heading', { name: 'Shed', level: 1 })).toBeVisible()
      await expect(page.locator('[data-label-from-batch]')).toHaveCount(0)
      expect(await batchesOf(page, inventory)).toMatchObject([{ unassigned: 5 }])
    })

    test('somebody else was faster', async ({ page }) => {
      const lamp = await fixtures.entry('Lamp')
      const saw = await fixtures.entry('Saw')
      const alert = page.getByRole('dialog').getByRole('alert')
      // The entry has another label by now.
      await page.goto(`/app/assign-label/${codes[0]}`)
      await expect(choice(page, lamp)).toBeVisible()
      await assign(page, codes[1], lamp)
      await confirm(page, lamp, codes[0], 'Lamp')
      await expect(alert).toHaveText(t('apiErrors.entryHasLabel'))
      await look(page, 'assign-entry-has-label')
      // The label has another entry by now.
      await page.goto(`/app/assign-label/${codes[0]}`)
      await expect(choice(page, saw)).toBeVisible()
      await assign(page, codes[0], cellar)
      await confirm(page, saw, codes[0], 'Saw')
      await expect(alert).toHaveText(t('apiErrors.labelAlreadyUsed'))
      // The label was voided while the form was open. What was typed isn't lost.
      await page.goto(`/app/assign-label/${codes[2]}`)
      await newArticle(page).click()
      await expect(page.locator('[data-new-label]')).toBeVisible()
      await call(page, 'DELETE', `/api/codes/batches/${batch.uuid}/`)
      await saveArticle(page, 'Hammer')
      await expect(page.getByText(text('gone'))).toBeVisible()
      await look(page, 'assign-voided')
      await expect(page.locator('input[name=name]')).toHaveValue('Hammer')
      await button(page, 'assignLabel.without').click()
      await page.locator('button[form=article-create-form]').click()
      await expect(page).toHaveURL(/\/app\/areas$/)
      const entries: Entry[] = await call(page, 'GET', `/api/entries/?inventory=${inventory}`)
      expect(entries.filter(({ name }) => name === 'Hammer')).toMatchObject([{ label_code: null }])
    })

    test('a label of another inventory than the open one', async ({ page }) => {
      const club = await newInventory(page, `Club ${Date.now()}`)
      try {
        const theirs = new Fixtures(page, club)
        const tent = await theirs.entry('Club tent')
        const [first, second, third] = await freeCodes(page, await newBatch(page, club, 3))
        const selected = () => page.evaluate(() => localStorage.getItem('selectedInventoryUuid'))
        await page.goto(`/i/${first}`)
        await expect(choice(page, tent)).toBeVisible()
        expect(await selected()).toBe(club)
        await expect(choice(page, cellar)).toHaveCount(0)

        // The address of the page itself, which stays as it is.
        await selectInventory(page, inventory)
        await page.goto(`/app/assign-label/${second}?scanner=external`)
        await expect(choice(page, tent)).toBeVisible()
        expect(await selected()).toBe(club)
        await confirm(page, tent, second, 'Club tent')
        await expect(assigned(page, second)).toBeVisible()
        await button(page, 'assignLabel.next').click()
        await expect(scannerField(page)).toBeFocused()

        // With the scanner, while things go into a box of the first inventory. The box doesn't come along.
        await selectInventory(page, inventory)
        const box = await entry(page, await fixtures.entry('Box here', { type: 'box', parent: cellar }))
        // The same address again is a reload, which opens the scanner like before.
        await page.goto('/app/dashboard')
        await openExternal(page)
        await type(page, box.identifier)
        await page.locator('[data-slot=sheet-content]').getByRole('button', { name: t('scanActions.putIn'), exact: true }).click()
        await expect(kept(page, box.name)).toBeVisible()
        await type(page, third)
        await expect(free(page, third)).toBeVisible()
        expect(await selected()).toBe(club)
        await expect(page.locator('[data-place]')).toHaveCount(0)
        await newArticle(page).click()
        await saveArticle(page, 'Club stove')
        await expect(assigned(page, third)).toBeVisible()
        const stock: Entry[] = await call(page, 'GET', `/api/entries/?inventory=${club}`)
        expect(stock.find(({ name }) => name === 'Club stove')).toMatchObject({ label_code: third })
      } finally {
        await deleteInventory(page, club)
      }
    })

    test('a free label is no place to move something to', async ({ page }) => {
      const lamp = await entry(page, await fixtures.entry('Lamp', { parent: cellar }))
      await openExternal(page)
      await type(page, lamp.identifier)
      await page.locator('[data-slot=sheet-content]').getByRole('button', { name: t('scanActions.move'), exact: true }).click()
      await type(page, codes[0])
      await expect(page.getByRole('alert')).toContainText(text('notAPlace', { code: shown(codes[0]), name: 'Lamp' }))
      await expect(page.getByRole('status').filter({ hasText: 'Lamp' })).toBeVisible()
      await expect(page).toHaveURL(/\/app\/codemanagement$/)
    })

    test('detach a label, and what the history says', async ({ page }) => {
      const lamp = await fixtures.entry('Lamp', { parent: cellar })
      await assign(page, codes[0], lamp)
      await page.goto(`/app/articles/${lamp}`)
      const card = page.locator(`[data-label-from-batch="${codes[0]}"]`)
      const detach = card.getByRole('button', { name: text('detach'), exact: true })
      await expect(card).toContainText(text('card', { code: shown(codes[0]) }))
      await expectNoSidewaysScrolling(page)
      await lookAt(page, card, 'assign-detach')

      const trigger = page.locator('[data-slot=collapsible-trigger]').filter({ has: page.getByText(t('history.title'), { exact: true }) })
      const history = page.locator('[data-slot=collapsible]').filter({ has: trigger }).getByRole('listitem')
      const changed = (before: string, after: string) => t('history.changed', { field: t('history.fields.label_code'), before, after })
      await trigger.click()
      await expect(history.first()).toContainText(changed('–', shown(codes[0])))

      await answerQuestions(page, { accept: false })
      await detach.click()
      await look(page, 'question-detach')
      await expect(detach).toBeEnabled()
      expect((await entry(page, lamp)).label_code).toBe(codes[0])
      const asked = await answerQuestions(page)
      const answer = answerOf(page, 'POST', `/api/codes/labels/${codes[0]}/unassign/`)
      await detach.click()
      await expect(card).toHaveCount(0)
      expect((await answer).request().postDataJSON()).toEqual({ entry: lamp })
      // The dialog of the app has a title and a text, the question of the browser was one sentence.
      expect(asked).toHaveLength(1)
      if (hasText('assignLabel.detachQuestion.title')) {
        expect(asked[0]).toContain(text('detachQuestion.title'))
        expect(asked[0]).toContain(text('detachQuestion.text', { code: shown(codes[0]), name: 'Lamp' }))
      } else expect(asked[0]).toBe(text('detachConfirm', { code: shown(codes[0]), name: 'Lamp' }))
      // The open history has it at once.
      await expect(history.first()).toContainText(changed(shown(codes[0]), '–'))
      await lookAt(page, trigger, 'assign-history')
      await expectNoSidewaysScrolling(page)

      // It is free again, for something else.
      await page.goto(`/i/${codes[0]}`)
      await expect(free(page, codes[0])).toBeVisible()
      await confirm(page, cellar, codes[0], 'Cellar')
      await expect(assigned(page, codes[0])).toBeVisible()
      await page.goto(`/app/areas/${cellar}`)
      await expect(card).toBeVisible()
      await expectNoSidewaysScrolling(page)
    })

    test('a page that is still open detaches nothing from another entry', async ({ page }) => {
      const lamp = await fixtures.entry('Lamp')
      const saw = await fixtures.entry('Saw')
      await assign(page, codes[0], lamp)
      await page.goto(`/app/articles/${lamp}`)
      const card = page.locator(`[data-label-from-batch="${codes[0]}"]`)
      await expect(card).toBeVisible()
      await call(page, 'POST', `/api/codes/labels/${codes[0]}/unassign/`, { entry: lamp })
      await assign(page, codes[0], saw)
      await answerQuestions(page)
      await card.getByRole('button', { name: text('detach'), exact: true }).click()
      await expect(card.getByRole('alert')).toHaveText(t('apiErrors.labelAlreadyUsed'))
      await expectNoSidewaysScrolling(page)
      expect((await entry(page, saw)).label_code).toBe(codes[0])
    })

    test('an entry that is there already goes into the kept place too', async ({ page }) => {
      test.skip(!hasText('assignLabel.moveToo'), 'an entry stays where it is')
      const attic = await fixtures.entry('Attic', { type: 'area' })
      const box = await fixtures.entry('Camping box', { type: 'box', parent: cellar })
      const names = ['Lamp', 'Stove', 'Pan', 'Tent']
      const [lamp, stove, pan, tent] = await Promise.all(names.map((name) => fixtures.entry(name, { parent: name === 'Tent' ? box : cellar })))
      const dialog = page.getByRole('dialog')
      const move = dialog.locator('input[name=move]')
      const submit = dialog.locator('button[type=submit]')
      const open = async (code: string, uuid: string) => {
        await page.goto(`/app/assign-label/${code}?place=${box}`)
        await choice(page, uuid).click()
        await expect(submit).toBeVisible()
      }
      await open(codes[0], lamp)
      await expect(move).toBeChecked()
      await expect(dialog).toContainText(text('moveToo', { place: 'Camping box' }))
      await look(page, 'assign-move-too')
      await expectNoSidewaysScrolling(page)
      await submit.click()
      await expect(assigned(page, codes[0])).toContainText(text('nextGoesInto', { place: 'Camping box' }))
      expect(await entry(page, lamp)).toMatchObject({ label_code: codes[0], parent: box })

      await open(codes[1], stove)
      await move.uncheck()
      await submit.click()
      await expect(assigned(page, codes[1])).toBeVisible()
      expect(await entry(page, stove)).toMatchObject({ label_code: codes[1], parent: cellar })

      // Not for what is in the box, or doesn't fit into it.
      await open(codes[2], tent)
      await expect(move).toHaveCount(0)
      await dialog.getByRole('button', { name: t('actions.cancel'), exact: true }).click()
      await choice(page, attic).click()
      await expect(submit).toBeVisible()
      await expect(move).toHaveCount(0)

      // Moving fails alone. The label stays, and trying again moves the entry.
      await open(codes[2], pan)
      await page.route(`**/api/entries/${pan}/move/`, (route) => route.fulfill({ status: 502, body: 'Bad gateway' }), { times: 1 })
      await submit.click()
      await expect(dialog.getByRole('alert')).toContainText(text('notMoved', { reason: '' }).trim())
      await expect(submit).toHaveText(t('labelBatches.tryAgain'))
      await look(page, 'assign-not-moved')
      expect(await entry(page, pan)).toMatchObject({ label_code: codes[2], parent: cellar })
      await submit.click()
      await expect(assigned(page, codes[2])).toBeVisible()
      expect(await entry(page, pan)).toMatchObject({ label_code: codes[2], parent: box })
    })

    test('the kept place is gone, or does not answer', async ({ page }) => {
      test.skip(!hasText('assignLabel.placeFailed'), 'both look the same')
      const box = await fixtures.entry('Camping box', { type: 'box', parent: cellar })
      const lamp = await fixtures.entry('Lamp', { parent: box })
      await page.goto(`/app/assign-label/${codes[0]}?place=${box}`)
      await expect(choice(page, lamp)).toBeVisible()
      const place = (url: URL) => url.pathname === '/api/entries/' && url.searchParams.get('ids') === box
      await page.route(place, (route) => route.abort())
      await confirm(page, lamp, codes[0], 'Lamp')
      const alert = assigned(page, codes[0]).getByRole('alert')
      await expect(alert).toContainText(text('placeFailed'))
      // Without the place, the next scan would do something else.
      await expect(button(page, 'assignLabel.next')).toBeDisabled()
      await look(page, 'assign-place-failed')
      await page.unroute(place)
      await alert.getByRole('button').click()
      await expect(assigned(page, codes[0])).toContainText(text('nextGoesInto', { place: 'Camping box' }))
      await expect(button(page, 'assignLabel.next')).toBeEnabled()

      await call(page, 'PATCH', `/api/entries/${lamp}/`, { parent: cellar })
      await call(page, 'DELETE', `/api/entries/${box}/`)
      await page.reload()
      await expect(assigned(page, codes[0])).toContainText(text('placeGone'))
      await button(page, 'assignLabel.next').click()
      await expect(page).toHaveURL(/\/app\/codemanagement$/)
    })

    test('a lost answer creates nothing twice', async ({ page }) => {
      test.skip(!hasText('assignLabel.placeFailed'), 'a lost answer is an error')
      // The server creates the entry, but its answer never arrives.
      const loseAnswer = async () => {
        let requests = 0
        await page.route((url) => url.pathname === '/api/entries/', async (route) => {
          if (route.request().method() !== 'POST') return route.fallback()
          requests += 1
          await route.fetch()
          await route.abort()
        })
        return () => requests
      }
      const named = async (name: string) =>
        (await call(page, 'GET', `/api/entries/?inventory=${inventory}`) as Entry[]).filter((found) => found.name === name)
      const requests = await loseAnswer()
      await page.goto(`/app/assign-label/${codes[0]}`)
      await newArticle(page).click()
      await saveArticle(page, 'Torque wrench')
      await expect(assigned(page, codes[0])).toContainText('Torque wrench')
      expect(requests()).toBe(1)
      expect(await named('Torque wrench')).toMatchObject([{ label_code: codes[0] }])

      await page.goto(`/app/assign-label/${codes[1]}`)
      await button(page, 'assignLabel.new.area').click()
      await page.getByRole('dialog').locator('input[name=name]').fill('Shed')
      await page.getByRole('dialog').locator('button[type=submit]').click()
      await expect(assigned(page, codes[1])).toContainText('Shed')
      expect(await named('Shed')).toMatchObject([{ label_code: codes[1] }])

      // The same for an entry that is there already.
      await page.route(`**/api/codes/labels/${codes[2]}/assign/`, async (route) => { await route.fetch(); await route.abort() }, { times: 1 })
      await page.goto(`/app/assign-label/${codes[2]}`)
      await confirm(page, cellar, codes[2], 'Cellar')
      const dialog = page.getByRole('dialog')
      await expect(dialog.getByRole('alert')).toHaveText(t('scanActions.errors.noAnswer'))
      await dialog.locator('button[type=submit]').click()
      await expect(assigned(page, codes[2])).toBeVisible()
    })

    test('two tabs with labels of two inventories leave each other alone', async ({ page, context }) => {
      test.skip(!hasText('assignLabel.switchInventory'), 'the page switches by itself')
      const name = `Club ${Date.now()}`
      const club = await newInventory(page, name)
      const own = (await call(page, 'GET', '/api/inventories/')).find(({ uuid }: { uuid: string }) => uuid === inventory).name
      const other = await context.newPage()
      try {
        await other.setViewportSize(viewport)
        const [theirs] = await freeCodes(page, await newBatch(page, club, 1))
        const loads = { page: 0, other: 0 }
        await page.goto(`/app/assign-label/${codes[0]}`)
        await expect(choice(page, cellar)).toBeVisible()
        await other.goto(`/app/assign-label/${theirs}`)
        await expect(free(other, theirs)).toBeVisible()
        page.on('load', () => { loads.page += 1 })
        other.on('load', () => { loads.other += 1 })
        const change = (tab: Page, inventoryName: string) => button(tab, 'assignLabel.switchInventory', { inventory: inventoryName })
        await expect(change(page, own)).toBeVisible()
        await look(page, 'assign-other-inventory')
        await expectNoSidewaysScrolling(page)
        await change(page, own).click()
        await expect(choice(page, cellar)).toBeVisible()
        await expect(change(other, `ZZ ${name}`)).toBeVisible()
        await change(other, `ZZ ${name}`).click()
        await expect(free(other, theirs)).toBeVisible()
        await expect(change(page, own)).toBeVisible()
        // One for each click.
        expect(loads).toEqual({ page: 1, other: 1 })
      } finally {
        await other.close()
        await deleteInventory(page, club)
      }
    })

    test('while collecting entries', async ({ page }) => {
      await useDrawnCamera(page)
      const lamp = await fixtures.entry('Lamp')
      await assign(page, codes[1], lamp)
      const message = t('apiErrors.labelUnassigned', { code: shown(codes[0]) })
      const main = page.getByRole('main')
      await page.goto('/app/selection')
      const field = main.getByRole('textbox', { name: t('collected.code'), exact: true })
      await field.fill(codes[0])
      await field.press('Enter')
      await expect(main.getByRole('alert')).toContainText(message)
      await look(page, 'collected-free-label')
      await expectNoSidewaysScrolling(page)
      await field.fill(codes[1])
      await field.press('Enter')
      await expect(main.getByRole('status').first()).toHaveText(t('collected.added', { name: 'Lamp' }))
      await expect(main.getByRole('alert')).toHaveCount(0)

      await button(page, 'collected.camera').click()
      await show(page, { identifier: codes[0] })
      await expect(main.getByText(message)).toBeVisible()
      await expect(page).toHaveURL(/\/app\/selection$/)
      await expect(main.getByRole('listitem').filter({ has: page.getByRole('button') })).toHaveCount(1)
    })

    test.describe('stocktake', () => {
      test.skip(!has('modules/stocktake/index.ts'), 'no stocktakes')

      test('a free label is no place and nothing on the list', async ({ page }) => {
        await useDrawnCamera(page)
        const lamp = await fixtures.entry('Lamp', { parent: cellar })
        await assign(page, codes[1], lamp)
        const message = t('apiErrors.labelUnassigned', { code: shown(codes[0]) })
        await page.goto('/app/stocktake')
        await button(page, 'stocktake.start.scan').click()
        await expect(page.getByText(t('scanner.description'))).toBeVisible()
        await show(page, { identifier: codes[0] })
        await expect(page.getByText(message)).toBeVisible()
        await look(page, 'stocktake-start-free-label')
        await expectNoSidewaysScrolling(page)

        const { uuid } = await call(page, 'POST', '/api/stocktake/stocktakes/', { inventory, place: cellar })
        await page.goto(`/app/stocktake/${uuid}`)
        const progress = page.locator('[data-progress]')
        await button(page, 'stocktake.scan.external').click()
        await type(page, codes[0])
        await expect(page.getByRole('alert')).toContainText(message)
        await look(page, 'stocktake-free-label')
        await expect(progress).toHaveAttribute('data-progress', '0/1')
        await type(page, codes[1])
        await expect(progress).toHaveAttribute('data-progress', '1/1')
        await button(page, 'stocktake.scan.camera').click()
        await expect(page.getByText(t('scanner.description'))).toBeVisible()
        await show(page, { identifier: codes[0] })
        await expect(page.getByText(message)).toBeVisible()
        await expect(page).toHaveURL(new RegExp(`/app/stocktake/${uuid}`))
      })
    })

    test('roles that may not edit entries', async ({ page, browser }) => {
      test.skip(!has('src/hooks/use-can.ts'), 'no roles')
      test.slow()
      const lamp = await fixtures.entry('Lamp')
      await assign(page, codes[1], lamp)
      for (const role of ['viewer', 'borrower'] satisfies Role[]) {
        const name = `${role}-${screen}-${Date.now()}`
        await addMember(page, name, role)
        const member = await signInAs(browser, name)
        await member.setViewportSize(viewport)
        await member.goto(`/i/${codes[0]}`)
        await expect(free(member, codes[0])).toHaveText(text('refused'))
        await expect(free(member, codes[0]).getByRole('button')).toHaveCount(0)
        await expect(free(member, codes[0]).getByRole('link')).toHaveCount(0)
        await look(member, `assign-${role}`)
        await expectNoSidewaysScrolling(member)

        await member.goto('/app/codemanagement')
        await expect(button(member, 'manageCodes.scan')).toBeVisible()
        await expect(member.getByTestId('labels-in-advance')).toHaveCount(0)
        await button(member, 'manageCodes.useExternalBarcodeScanner').click()
        await type(member, codes[0])
        await expect(member.getByRole('alert')).toContainText(t('apiErrors.labelUnassigned', { code: shown(codes[0]) }))
        await expect(member).toHaveURL(/\/app\/codemanagement$/)

        await member.goto(`/app/articles/${lamp}`)
        await expect(member.getByRole('heading', { name: 'Lamp', level: 1 })).toBeVisible()
        await expect(member.locator('[data-label-from-batch]')).toHaveCount(0)
        await member.context().close()
      }

      // Whoever isn't in the inventory only learns that nothing was found.
      const name = `stranger-${screen}-${Date.now()}`
      await call(page, 'POST', '/api/users/', { username: name, name, email: `${name}@example.org`, password: 'a-password-only-for-the-ui-tests' })
      const stranger = await signInAs(browser, name)
      await stranger.goto(`/i/${codes[0]}`)
      await expect(stranger.getByRole('heading', { name: t('scanCode.notFoundTitle') })).toBeVisible()
      await stranger.context().close()
    })

    test('an editor assigns, and a long list comes in steps', async ({ page, browser }) => {
      test.skip(!has('src/hooks/use-can.ts'), 'no roles')
      test.slow()
      await fixtures.entry('Zither')
      for (let number = 1; number <= 51; number += 1) await fixtures.entry(`Part ${String(number).padStart(2, '0')}`)
      const name = `editor-${screen}-${Date.now()}`
      await addMember(page, name, 'editor')
      const editor = await signInAs(browser, name)
      await editor.setViewportSize(viewport)
      await editor.goto(`/i/${codes[0]}`)
      const list = editor.locator('button[data-entry]')
      // The cellar and the zither come along with the 51 parts.
      await expect(list).toHaveCount(50)
      await button(editor, 'assignLabel.more_other', { count: 3 }).click()
      await expect(list).toHaveCount(53)
      await editor.getByRole('searchbox').first().fill('Zither')
      await expect(list).toHaveCount(1)
      await expectNoSidewaysScrolling(editor)
      await list.click()
      await editor.getByRole('dialog').locator('button[type=submit]').click()
      await expect(assigned(editor, codes[0])).toContainText('Zither')
      await editor.context().close()
    })
  })
}
