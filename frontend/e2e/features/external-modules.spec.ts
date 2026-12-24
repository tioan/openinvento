import { readFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { appDirectory, has, hasText, locale, t } from '../support.ts'
import { Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnBoth } from './helpers.ts'

// The modules come from build-catalog.py. start-backend.ts serves the catalog and restarts the backend like the container.
const text = (key: string, values?: Record<string, string>) => t(`settings.admin.externalModules.${key}`, values)
/** The texts that the example module brings along. */
const notes = (key: string): string =>
  JSON.parse(readFileSync(path.join(appDirectory, `module-sdk/example/example_notes/frontend/locales/${locale.slice(0, 2)}.json`), 'utf8'))[key]

/** The version of the example module, and the update of it that build-catalog.py makes. */
const version: string = JSON.parse(readFileSync(path.join(appDirectory, 'module-sdk/example/example_notes/module.json'), 'utf8')).version
const update = version.replace(/^(\d+)\.(\d+)\..*$/, (_, major, minor) => `${major}.${Number(minor) + 1}.0`)

/** The name in the catalog, or the translated one while the frontend of the module is loaded. */
const example = new RegExp(`^(Example notes|${notes('name')})$`)

const tellCatalog = async (page: Page, message: string) => {
  expect((await page.request.post(`http://127.0.0.1:${process.env.E2E_CATALOG_PORT}/${message}`)).ok()).toBe(true)
}

/** Trying a module starts OpenInvento once more with a copy of the database and runs all migrations that are open. */
const tried = { timeout: 60_000 }

type Name = string | RegExp

async function openModules(page: Page) {
  await page.goto('/app/settings')
  await page.getByRole('button', { name: t('settings.admin.modules.title') }).click()
  await expect(section(page).getByRole('heading', { name: text('catalog') })).toBeVisible()
}

async function restart(page: Page) {
  page.once('dialog', (dialog) => void dialog.accept())
  // The page loads itself again once the server is back.
  const loaded = page.waitForEvent('load', { timeout: 60_000 })
  await section(page).getByRole('button', { name: text('restartNow'), exact: true }).click()
  await expect(section(page).getByText(text('restarting'))).toBeVisible()
  await loaded
  await openModules(page)
  await expect(section(page).getByText(text('nextStart'))).toHaveCount(0)
}

/** What an administrator does on the server, which starts it again: see start-backend.ts. */
async function onServer(page: Page, action: string) {
  const start = async () => {
    const response = await page.request.get('/api/external-modules/').catch(() => null)
    return response?.ok() ? ((await response.json()) as { start: string }).start : null
  }
  const before = await start()
  await tellCatalog(page, action)
  await expect.poll(async () => { const now = await start(); return now !== null && now !== before }, { timeout: 60_000 }).toBe(true)
}

const section = (page: Page) => page.getByRole('region', { name: text('title') })
const list = (page: Page, heading: string) => section(page).locator('div.grid').filter({ has: page.getByRole('heading', { name: text(heading), exact: true }) })
const offered = (page: Page, name: Name) => list(page, 'catalog').getByRole('listitem').filter({ has: page.getByText(name, { exact: true }) })
const installed = (page: Page, name: Name) => list(page, 'installed').getByRole('listitem').filter({ has: page.getByText(name, { exact: true }) })

async function toggle(page: Page, name: Name, on: boolean) {
  // Loads the page again, because the frontend of the module comes or goes.
  await Promise.all([page.waitForEvent('load'), page.getByRole('switch', { name, exact: true }).click()])
  await openModules(page)
  await expect(page.getByRole('switch', { name, exact: true })).toBeChecked({ checked: on })
}

async function install(page: Page, name: Name, look = false) {
  await offered(page, name).getByRole('button').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText(text('warning'))
  if (look) await expectFitsOnBoth(page)
  await dialog.getByRole('button', { name: text('install'), exact: true }).click()
  await expect(dialog).toHaveCount(0)
}

async function remove(page: Page, name: Name, withData: boolean) {
  await toggle(page, name, false)
  await installed(page, name).getByRole('button', { name: text('remove'), exact: true }).click()
  const dialog = page.getByRole('dialog')
  if (withData) {
    await dialog.getByRole('switch').click()
    await expect(dialog).toContainText(text('deleteDataWarning'))
    await expectFitsOnBoth(page)
  }
  await dialog.getByRole('button', { name: text(withData ? 'removeWithData' : 'remove'), exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await restart(page)
  await expect(installed(page, name)).toHaveCount(0)
}

test('install, use, update and remove a module from the catalog', async ({ page }) => {
  test.skip(!has('src/components/settings/ExternalModules.tsx'), 'there is no catalog of modules')
  test.setTimeout(400_000)
  await tellCatalog(page, 'index-1.json')
  await page.goto('/app/areas')
  const things = new Fixtures(page, (await selectedInventory(page)).uuid)
  const article = await things.entry('Drill with notes')
  try {
    await openModules(page)
    await expectFitsOnBoth(page)
    await install(page, example, true)
    await expect(section(page)).toContainText(text('done', { name: 'Example notes', version }), tried)
    await expect(section(page)).toContainText(text('nextStart'))
    await expect(page.getByRole('switch', { name: example, exact: true })).toHaveCount(0)
    await expectFitsOnBoth(page)

    await restart(page)
    await toggle(page, example, true)
    await expectFitsOnBoth(page)

    // The card on the article, with the components and colors of the app.
    await page.goto(`/app/articles/${article}`)
    const card = page.locator('section').filter({ has: page.getByRole('heading', { name: notes('name'), exact: true }) }).last()
    await card.getByRole('textbox').fill('The chuck key is in the lid')
    await card.getByRole('button', { name: notes('add'), exact: true }).click()
    await expect(card.getByRole('listitem')).toHaveText('The chuck key is in the lid')
    await expect(card).toHaveCSS('display', 'grid')
    await expectFitsOnBoth(page)
    // The page, from the sidebar, and its link back to the article without loading the app again.
    await page.goto('/app/areas')
    await page.getByRole('link', { name: notes('name'), exact: true }).click()
    await expect(page.getByRole('heading', { name: notes('name'), exact: true })).toBeVisible()
    await expect(page.getByRole('main')).toContainText('The chuck key is in the lid')
    await expectFitsOnBoth(page)
    await page.getByRole('main').getByRole('link', { name: 'Drill with notes' }).click()
    await expect(card.getByRole('listitem')).toHaveText('The chuck key is in the lid')

    // An update says what the new version does in addition, and keeps the notes.
    await tellCatalog(page, 'index-2.json')
    await openModules(page)
    await offered(page, example).getByRole('button', { name: text('update', { version: update }) }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toContainText(`${t('settings.admin.modules.uses.outbound')} ${text('newUse')}`)
    await expectFitsOnBoth(page)
    await dialog.getByRole('button', { name: text('updateConfirm'), exact: true }).click()
    await expect(installed(page, example)).toContainText(text('stillRunning', { version }), tried)
    await restart(page)
    await expect(installed(page, example)).toContainText(text('version', { version: update }))
    await page.goto('/app/example-notes')
    await expect(page.getByRole('main')).toContainText('The chuck key is in the lid')

    // The catalog withdraws the version.
    await tellCatalog(page, 'index-3.json')
    await openModules(page)
    await expect(installed(page, example)).toContainText(text('withdrawnReason', { reason: 'It loses notes.' }))
    await expectFitsOnBoth(page)

    // Without its data. The example is there again afterwards, but empty.
    await remove(page, example, true)
    await install(page, example)
    await expect(section(page)).toContainText(text('done', { name: 'Example notes', version }), tried)
    await restart(page)
    await toggle(page, example, true)
    await page.goto('/app/example-notes')
    await expect(page.getByRole('main')).toContainText(notes('empty'))
    // Removed, and its data stays.
    await openModules(page)
    await remove(page, example, false)
  } finally {
    await page.goto('/app/areas')
    await things.remove()
  }
})

test('a broken module does not break the app', async ({ page }) => {
  test.skip(!has('src/components/settings/ExternalModules.tsx'), 'there is no catalog of modules')
  test.setTimeout(240_000)
  await openModules(page)
  await install(page, 'Does not start')
  await expect(section(page)).toContainText(text('errors.module_trial_failed'), tried)
  await expect(section(page)).toContainText('This module does not start')
  await expect(installed(page, 'Does not start')).toHaveCount(0)
  await expectFitsOnBoth(page)

  await install(page, 'Broken frontend')
  await expect(section(page)).toContainText(text('done', { name: 'Broken frontend', version: '1.0.0' }), tried)
  await restart(page)
  await toggle(page, 'Broken frontend', true)
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  await openModules(page)
  await remove(page, 'Broken frontend', false)
})

test('a public page opens when a proxy sends the list of modules to its login', async ({ browser }) => {
  test.skip(!has('src/slots/external-modules.ts'), 'there are no external modules')
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, locale })
  const page = await context.newPage()
  let asked = 0
  let loads = 0
  page.on('load', () => { loads += 1 })
  // The login of the proxy is on another origin and doesn't allow requests from here.
  await page.route('**/api/modules/external/', (route) => {
    asked += 1
    return route.fulfill({ status: 302, headers: { location: `http://127.0.0.1:${process.env.E2E_CATALOG_PORT}/login` } })
  })
  await page.goto('/auth/login')
  await expect(page.locator('#identifier')).toBeVisible()
  // Without the module list the page neither loads itself again nor asks the visitor to sign in to the proxy.
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect({ asked, loads }).toEqual({ asked: 1, loads: 1 })
  await context.close()
})

// The indexes of the next two tests are newer than those above, which are refused from here on.

/** Whether the page of the example module is there. */
async function expectNotesPage(page: Page, there: boolean) {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: notes('name'), exact: true })).toHaveCount(there ? 1 : 0)
}

test('modules keep running when the catalog changes its key', async ({ page }) => {
  test.skip(!hasText('settings.admin.externalModules.installAgain'), 'a change of the key stops the modules')
  test.setTimeout(400_000)
  await tellCatalog(page, 'index-4.json')
  await openModules(page)
  const day = new Date('2026-12-24T00:00').toLocaleDateString(locale, { dateStyle: 'medium' })
  await expect(section(page)).toContainText(text('signedOn', { date: day }))
  await install(page, example)
  await expect(section(page)).toContainText(text('done', { name: 'Example notes', version: '1.0.0' }), tried)
  await restart(page)
  await toggle(page, example, true)

  // As described: trust both keys, open the page once, then trust only the new one.
  await tellCatalog(page, 'index-5.json')
  await onServer(page, 'keys-both')
  await openModules(page)
  // Only then the server has loaded the catalog.
  await expect(offered(page, example)).toContainText(text('isInstalled'))
  await expect(section(page).getByText(text('nextStart'))).toHaveCount(0)
  await onServer(page, 'keys-second')
  await expectNotesPage(page, true)

  // Without the visit in between, the module stops. Opening the page and restarting repairs it.
  await tellCatalog(page, 'index-6.json')
  await onServer(page, 'keys-first')
  await expectNotesPage(page, false)
  await openModules(page)
  await expect(section(page)).toContainText(text('nextStart'))
  await expect(offered(page, example)).toContainText(text('isInstalled'))
  await restart(page)
  await expectNotesPage(page, true)

  // Without its files, the same version can be installed again.
  await onServer(page, 'lose-files')
  await openModules(page)
  await expect(offered(page, example).getByRole('button', { name: text('installAgain'), exact: true })).toBeVisible()
  await expectFitsOnBoth(page)
  await install(page, example)
  await expect(section(page)).toContainText(text('done', { name: 'Example notes', version: '1.0.0' }), tried)
  await restart(page)
  await expectNotesPage(page, true)
  await openModules(page)
  await remove(page, example, true)
})

test('external modules can have list actions and public pages', async ({ page, browser }) => {
  test.skip(!hasText('settings.admin.externalModules.installAgain'), 'external modules can not register them')
  test.setTimeout(400_000)
  // The state after the test before this one, if that ran.
  await tellCatalog(page, 'index-6.json')
  await openModules(page)
  for (const name of ['More places', 'Hidden page']) {
    await install(page, name)
    await expect(section(page)).toContainText(text('done', { name, version: '1.0.0' }), tried)
  }
  await restart(page)
  page.once('dialog', (dialog) => void dialog.accept())
  await toggle(page, 'More places', true)
  await toggle(page, 'Hidden page', true)
  const things = new Fixtures(page, (await selectedInventory(page)).uuid)
  try {
    const area = await things.entry('Shed with chosen things', { type: 'area' })
    await things.entry('Chosen drill', { parent: area })
    await page.goto(`/app/areas/${area}`)
    await button(page, 'inventory.selection.start').click()
    await page.getByRole('checkbox', { name: 'Chosen drill' }).click()
    const toolbar = page.getByRole('toolbar', { name: t('inventory.selection.label') })
    // Only the module that lists "list-actions" has a button.
    await expect(toolbar.getByRole('button', { name: 'Show the chosen' })).toHaveCount(1)
    await toolbar.getByRole('button', { name: 'Show the chosen' }).click()
    await expect(page.getByRole('dialog')).toContainText('Chosen drill')
    await page.keyboard.press('Escape')
    await expect(toolbar).toHaveCount(0)

    const visitor = await browser.newContext({ storageState: { cookies: [], origins: [] }, locale })
    const outside = await visitor.newPage()
    const errors: string[] = []
    outside.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()) })
    await outside.goto('/public/more_places/hello/visitor')
    await expect(outside.getByRole('heading', { name: 'Hello visitor' })).toBeVisible()
    await outside.goto('/public/hidden_page/hello/visitor')
    await expect.poll(() => errors.join()).toContain('"hidden_page" can\'t have public pages')
    await expect(outside.getByRole('heading', { name: 'Hello visitor' })).toHaveCount(0)
    await visitor.close()
  } finally {
    await page.goto('/app/areas')
    await things.remove()
  }
  await openModules(page)
  await remove(page, 'More places', false)
  await remove(page, 'Hidden page', false)
})
