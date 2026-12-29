import { expect, test, type Page } from '@playwright/test'
import { hasText, locale, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { answerQuestions, button, expectFitsOnBoth, expectFitsOnPhone, look, openEditor, picture } from './helpers.ts'

test.skip(!hasText('templates.saveAs'), 'no templates for entries')

let fixtures: Fixtures
let area: string
let suffix: string

test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
  suffix = `${Date.now()}`
  area = await fixtures.entry(`Hall ${suffix}`, { type: 'area' })
})

test.afterEach(async ({ page }) => {
  // Those of a test are made in the app, so the fixtures don't know them.
  for (const { uuid, name } of await templates(page)) if (name.includes(suffix)) await call(page, 'DELETE', `/api/entry-templates/${uuid}/`)
  await fixtures.remove()
})

type Template = { uuid: string; name: string; type: string; image: string | null }
type Stored = {
  uuid: string; name: string; parent: string | null; description: string | null; quantity: number; stock_tracking: boolean
  icon: string | null; category: string | null; image: string | null
  tag_details: { name: string }[]; field_values: { key: string; value: unknown }[]
}

const templates = async (page: Page): Promise<Template[]> => call(page, 'GET', `/api/entry-templates/?inventory=${fixtures.inventory}`)
const heading = (page: Page, name: string) => page.getByRole('heading', { name, exact: true, level: 1 })
const dialog = (page: Page) => page.getByRole('dialog')
const submit = (page: Page) => dialog(page).locator('button[type=submit]')
const nameField = (page: Page) => page.locator('input[name=name]')

async function inside(page: Page, parent: string): Promise<Stored[]> {
  const entries: Stored[] = await call(page, 'GET', `/api/entries/?inventory=${fixtures.inventory}`)
  return entries.filter((entry) => entry.parent === parent)
}

/** The value without an empty one, which a form also stores. */
const valueOf = (entry: Stored, key: string) => entry.field_values.find((value) => value.key === key)?.value || undefined

async function choose(page: Page, template: string) {
  await button(page, 'templates.template').click()
  // On a phone it is a sheet, on a desktop a popover. Both are dialogs, and the last one is on top.
  await dialog(page).last().getByRole('button', { name: template, exact: true }).click()
}

/** An entry with everything that a template takes over. */
async function original(page: Page, name: string, type: string) {
  const tag = await fixtures.create('tags', { name: `Loud ${suffix}`, color: '#112233' })
  const entry = await fixtures.entry(name, {
    type, parent: area, description: 'Blue and heavy', manufacturer: 'Bosch', tags: [tag],
    ...(type === 'article' ? { quantity: 3, stock_tracking: true, icon: 'Drill' } : {}),
  })
  const file = await picture(page, 'photo.jpg', 'blue')
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const answer = await page.request.patch(`/api/entries/${entry}/`, {
    multipart: { image: file }, headers: { 'X-CSRFToken': token, Referer: page.url() },
  })
  expect(answer.ok()).toBe(true)
  return entry
}

test('an article becomes a template, and new articles start with it', async ({ page }) => {
  const article = await original(page, `Drill ${suffix}`, 'article')
  await page.goto(`/app/articles/${article}`)
  await expect(heading(page, `Drill ${suffix}`)).toBeVisible()
  await page.waitForLoadState('networkidle')
  await look(page, 'template-article-buttons')
  await expectFitsOnBoth(page)

  await button(page, 'templates.moreCopying').click()
  await look(page, 'template-article-menu')
  await page.getByRole('menuitem', { name: t('templates.saveAs') }).click()
  await expect(nameField(page).last()).toHaveValue(`Drill ${suffix}`)
  await dialog(page).locator('input[name=name]').fill(`Drills ${suffix}`)
  await look(page, 'template-save')
  await submit(page).click()
  await expect(dialog(page).getByRole('status')).toHaveText(t('templates.savedText', { name: `Drills ${suffix}` }))
  await look(page, 'template-saved')

  // The settings list it and lead to the filled in form.
  await submit(page).click()
  await expect(page).toHaveURL(/\/app\/inventory-settings\/templates$/)
  const row = page.getByRole('main').getByRole('listitem').filter({ hasText: `Drills ${suffix}` })
  await expect(row).toBeVisible()
  await look(page, 'template-settings')
  await expectFitsOnBoth(page)
  await row.getByRole('link', { name: t('templates.createArticle') }).or(row.getByRole('button', { name: t('templates.createArticle') })).click()
  await expect(nameField(page)).toHaveValue(`Drill ${suffix}`)
  await expect(page.locator('input[name=quantity]')).toHaveValue('3')
  await expect(page.locator('textarea[name=description]')).toHaveValue('Blue and heavy')
  await expect(page.getByLabel(t('inventory.fields.manufacturer'), { exact: true })).toHaveValue('Bosch')
  await expect(page.getByRole('main').getByText(`Loud ${suffix}`).first()).toBeVisible()
  await expect(page.locator('#article-create-form').getByRole('img').first()).toBeVisible()
  await look(page, 'template-article-form')
  await expectFitsOnBoth(page)

  await nameField(page).fill(`Second ${suffix}`)
  await page.locator('button[form=article-create-form]').click()
  await expect(page).toHaveURL(/\/app\/areas$/)
  const entries: Stored[] = await call(page, 'GET', `/api/entries/?inventory=${fixtures.inventory}`)
  const created = entries.find(({ name }) => name === `Second ${suffix}`)!
  expect(created).toMatchObject({ description: 'Blue and heavy', quantity: 3, stock_tracking: true, icon: 'Drill' })
  expect(created.tag_details.map(({ name }) => name)).toEqual([`Loud ${suffix}`])
  expect(valueOf(created, 'manufacturer')).toBe('Bosch')
  expect(created.image).toBeTruthy()
  await call(page, 'DELETE', `/api/entries/${created.uuid}/`)
})

test('the form of an article asks before a template replaces what was typed', async ({ page }) => {
  for (const [name, entry_name] of [['Saws', 'Saw'], ['Nails', '']]) {
    await call(page, 'POST', '/api/entry-templates/', { inventory: fixtures.inventory, type: 'article', name: `${name} ${suffix}`, entry_name, description: `About ${name}` })
  }
  const questions: string[] = []
  let accept = false
  page.on('dialog', (question) => { questions.push(question.message()); void (accept ? question.accept() : question.dismiss()) })
  await page.goto(`/app/areas/${area}/articles/new`)
  const description = page.locator('textarea[name=description]')

  await choose(page, `Saws ${suffix}`)
  await expect(nameField(page)).toHaveValue('Saw')
  // Nothing of the user's own is lost, so there is no question.
  await choose(page, `Nails ${suffix}`)
  await expect(description).toHaveValue('About Nails')
  await expect(nameField(page)).toHaveValue('')
  expect(questions).toEqual([])

  await nameField(page).fill('My nail')
  await choose(page, `Saws ${suffix}`)
  expect(questions).toEqual([t('templates.confirmReplace')])
  await expect(nameField(page)).toHaveValue('My nail')
  accept = true
  await choose(page, `Saws ${suffix}`)
  await expect(nameField(page)).toHaveValue('Saw')

  // A field counts too.
  await page.getByLabel(t('inventory.fields.manufacturer'), { exact: true }).fill('Bosch')
  await choose(page, t('templates.none'))
  await expect(nameField(page)).toHaveValue('')
  await expect(page.getByLabel(t('inventory.fields.manufacturer'), { exact: true })).toHaveValue('')
  expect(questions).toHaveLength(3)
})

test('the photo of a template can be left out', async ({ page }) => {
  await original(page, `Drill ${suffix}`, 'article')
  const [entry] = await inside(page, area)
  const template = await call(page, 'POST', '/api/entry-templates/', { from_entry: entry.uuid, name: `Drills ${suffix}` })
  await page.goto(`/app/articles/new?template=${template.uuid}`)
  await expect(nameField(page)).toHaveValue(`Drill ${suffix}`)
  await page.getByRole('main').getByRole('button', { name: t('articles.page.fields.removeImage'), exact: true }).click()
  await nameField(page).fill(`Bare ${suffix}`)
  await page.locator('button[form=article-create-form]').click()
  await expect(page).toHaveURL(/\/app\/areas$/)
  const entries: Stored[] = await call(page, 'GET', `/api/entries/?inventory=${fixtures.inventory}`)
  const created = entries.find(({ name }) => name === `Bare ${suffix}`)!
  expect(created.image).toBeNull()
  expect(created.description).toBe('Blue and heavy')
  await call(page, 'DELETE', `/api/entries/${created.uuid}/`)
})

for (const { type, path } of [{ type: 'box', path: 'boxes' }, { type: 'shelf', path: 'shelves' }] as const) {
  test(`a new ${type} starts with a template`, async ({ page }) => {
    const name = `Original ${suffix}`
    const entry = await original(page, name, type)
    await page.goto(`/app/${path}/${entry}`)
    await expect(heading(page, name)).toBeVisible()
    await button(page, 'templates.saveAs').click()
    await submit(page).click()
    await expect(dialog(page).getByRole('status')).toBeVisible()
    await dialog(page).getByRole('button', { name: t('actions.close') }).click()
    await expect(dialog(page)).toHaveCount(0)
    await look(page, `template-${type}-buttons`)
    await expectFitsOnBoth(page)

    await page.goto(`/app/areas/${area}`)
    await expect(heading(page, `Hall ${suffix}`)).toBeVisible()
    await page.getByRole('main').getByRole('button', { name: t(`areas.detail.actions.${type}`), exact: true }).first().click()
    // What was typed stays, and an untouched name is filled in.
    await nameField(page).fill('Mine')
    await choose(page, name)
    await expect(nameField(page)).toHaveValue('Mine')
    await nameField(page).fill('')
    await choose(page, t('templates.none'))
    await expect(dialog(page).locator('[data-template-extras]')).toHaveCount(0)
    await choose(page, name)
    await expect(nameField(page)).toHaveValue(name)
    const extras = new Intl.ListFormat(locale, { type: 'unit', style: 'long' }).format([
      t('templates.extras.description'), t('templates.extras.fields_one', { count: 1 }),
      t('templates.extras.tags_one', { count: 1 }), t('templates.extras.photo'),
    ])
    await expect(dialog(page).locator('[data-template-extras]')).toHaveText(t('templates.alsoIncluded', { extras }))
    await look(page, `template-new-${type}`)
    await expectFitsOnPhone(page)
    await nameField(page).fill(`New ${type}`)
    await submit(page).click()
    await expect(dialog(page)).toHaveCount(0)

    const created = (await inside(page, area)).find((stored) => stored.name === `New ${type}`)!
    expect(created.description).toBe('Blue and heavy')
    expect(valueOf(created, 'manufacturer')).toBe('Bosch')
    expect(created.image).toBeTruthy()
  })
}

test('a new area starts with a template', async ({ page }) => {
  await call(page, 'POST', '/api/entry-templates/', { inventory: fixtures.inventory, type: 'area', name: `Rooms ${suffix}`, entry_name: `Room ${suffix}`, description: 'Dry' })
  await page.goto('/app/areas')
  await button(page, 'areas.newArea').first().click()
  await choose(page, `Rooms ${suffix}`)
  await expect(nameField(page)).toHaveValue(`Room ${suffix}`)
  await submit(page).click()
  await expect(page.getByRole('heading', { name: `Room ${suffix}` })).toBeVisible()
  const entries: Stored[] = await call(page, 'GET', `/api/entries/?inventory=${fixtures.inventory}&type=area`)
  const room = entries.find(({ name }) => name === `Room ${suffix}`)!
  expect(room.description).toBe('Dry')
  await call(page, 'DELETE', `/api/entries/${room.uuid}/`)
})

test('the settings create, change and delete a template', async ({ page }) => {
  await page.goto('/app/inventory-settings/templates')
  await button(page, 'templates.new').click()
  await nameField(page).fill(`Saws ${suffix}`)
  await dialog(page).locator('input[name=entry_name]').fill('Saw')
  await (await openEditor(dialog(page), dialog(page).locator('textarea[name=description]'), t('areas.detail.fields.description'))).fill('Sharp')
  await dialog(page).locator('input[name=quantity]').fill('2')
  await dialog(page).getByLabel(t('inventory.fields.manufacturer'), { exact: true }).fill('Bahco')
  const saw = await picture(page, 'saw.jpg', 'green')
  // A large photo takes a while to scale down. Saving waits for it.
  await page.evaluate(() => {
    const toBlob = HTMLCanvasElement.prototype.toBlob
    HTMLCanvasElement.prototype.toBlob = function (...options) { setTimeout(() => toBlob.apply(this, options), 1500) }
  })
  await dialog(page).locator('input[type=file]').setInputFiles(saw)
  // A barcode or a serial number belongs to one piece.
  await expect(dialog(page).getByLabel(t('inventory.fields.serial_number'), { exact: true })).toHaveCount(0)
  await look(page, 'template-form')
  await expectFitsOnPhone(page)
  await submit(page).click()
  await expect(dialog(page)).toHaveCount(0)
  const row = page.getByRole('main').getByRole('listitem').filter({ hasText: `Saws ${suffix}` })
  await expect(row).toContainText(t('templates.extras.fields_one', { count: 1 }))
  await expect(row.locator('img')).toBeVisible()

  // The same name again is refused, in the language of the user.
  await button(page, 'templates.new').click()
  await nameField(page).fill(`Saws ${suffix}`)
  await submit(page).click()
  await expect(dialog(page).getByRole('alert')).toHaveText(t('templates.errors.nameTaken'))
  await dialog(page).getByRole('button', { name: t('actions.cancel') }).click()

  await row.getByRole('button', { name: t('templates.edit', { name: `Saws ${suffix}` }) }).click()
  await expect(dialog(page).locator('input[name=quantity]')).toHaveValue('2')
  await expect(dialog(page).getByLabel(t('inventory.fields.manufacturer'), { exact: true })).toHaveValue('Bahco')
  await nameField(page).fill(`Hand saws ${suffix}`)
  await dialog(page).getByRole('button', { name: t('articles.page.fields.removeImage'), exact: true }).click()
  await submit(page).click()
  await expect(dialog(page)).toHaveCount(0)
  const renamed = page.getByRole('main').getByRole('listitem').filter({ hasText: `Hand saws ${suffix}` })
  await expect(renamed).toBeVisible()
  await expect(renamed.locator('img')).toHaveCount(0)

  await answerQuestions(page)
  await renamed.getByRole('button', { name: t('templates.delete', { name: `Hand saws ${suffix}` }) }).click()
  await expect(renamed).toHaveCount(0)
  expect((await templates(page)).filter(({ name }) => name.includes(suffix))).toEqual([])
})
