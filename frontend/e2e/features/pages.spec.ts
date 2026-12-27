// Opens every page of the app once. The list comes from the code, so a new page without a test here is noticed.
import { readdirSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { expect, test, type Page, type Response } from '@playwright/test'
import { frontendDirectory, has, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { freeCodes, newBatch, type Batch } from './labels.ts'

const read = (file: string) => readFileSync(path.join(frontendDirectory, file), 'utf8')
const paths = (text: string) => Array.from(text.matchAll(/\bpath: "([^"]+)"/g), (match) => match[1])

const corePages = paths(/const coreAppRoutes[^]*?\n\];?/.exec(read('src/main.tsx'))?.[0] ?? '')
const modulePages = readdirSync(path.join(frontendDirectory, 'modules'))
  .filter((name) => has(`modules/${name}/index.ts`))
  .flatMap((name) => Array.from(read(`modules/${name}/index.ts`).matchAll(/^registerPage\(\{[^]*?\}\)$/gm), ([page]) => paths(page)).flat())

/** Opens pages one after the other and collects what goes wrong on them. */
class Visitor {
  private problems: string[] = []
  private page: Page

  constructor(page: Page, expected: (response: Response) => boolean = () => false) {
    this.page = page
    page.on('pageerror', (error) => this.problems.push(`error: ${error.message}`))
    page.on('response', (response) => {
      if (response.status() >= 400 && !expected(response)) this.problems.push(`${response.status()} ${response.request().method()} ${response.url()}`)
    })
  }

  async check(name: string, open: () => Promise<unknown>) {
    this.problems = []
    await open()
    await this.page.waitForLoadState('networkidle')
    const main = this.page.getByRole('main').first()
    await expect.soft(main, `${name} shows something`).toContainText(/\S/)
    await expect.soft(this.page.getByRole('heading', { name: t('errorPage.title'), exact: true, level: 1 }), `${name} doesn't end in the error page`).toHaveCount(0)
    expect.soft(this.problems, `${name} opens without errors`).toEqual([])
  }

  async open(address: string) {
    await this.check(address, () => this.page.goto(address))
    expect.soft(new URL(this.page.url()).pathname, 'the page stays open').toBe(address)
  }
}

test('every page of the app opens', async ({ page }) => {
  test.setTimeout(120_000)
  expect(corePages.length).toBeGreaterThan(10)
  await page.goto('/app/dashboard')
  const { uuid } = await selectedInventory(page)
  const things = new Fixtures(page, uuid)
  let batch: Batch | undefined
  try {
    const area = await things.entry('Every page: area', { type: 'area' })
    const shelf = await things.entry('Every page: shelf', { type: 'shelf', parent: area })
    const box = await things.entry('Every page: box', { type: 'box', parent: shelf })
    const article = await things.entry('Every page: article', { parent: box })
    const values: Record<string, string> = {
      ':areaId': area, ':shelfId': shelf, ':boxId': box, ':articleId': article, ':section': 'general',
    }
    // A label that was printed in advance and is still free.
    if (corePages.includes('assign-label/:code')) {
      batch = await newBatch(page, uuid, 1)
      values[':code'] = (await freeCodes(page, batch))[0]
    }
    // Core also asks modules that are off, and for the public page of entries that have none. No entry has a free label.
    const visitor = new Visitor(page, (response) => response.status() === 404 && /\/api\/(ai_assistant|publicpage|codes\/lookup)\//.test(response.url()))
    for (const name of corePages) {
      const address = name.replace(/:\w+/g, (key) => values[key] ?? key)
      expect(address, 'this test knows a value for each part of the address').not.toContain(':')
      await test.step(name, () => visitor.open(`/app/${address}`))
    }
  } finally {
    if (batch) await call(page, 'DELETE', `/api/codes/batches/${batch.uuid}/`)
    await things.remove()
  }
})

test('every page of a module opens', async ({ page }) => {
  test.setTimeout(180_000)
  expect(modulePages.length).toBeGreaterThan(0)
  await page.goto('/app/dashboard')
  const { uuid } = await selectedInventory(page)
  const things = new Fixtures(page, uuid)
  const settings = await call(page, 'GET', '/api/instance-settings/')
  const fitting = settings.available_modules.filter((module: { problem: unknown }) => !module.problem)
  await call(page, 'PATCH', '/api/instance-settings/', { enabled_modules: fitting.map((module: { name: string }) => module.name) })
  try {
    const values: Record<string, string> = {}
    if (modulePages.includes('collections/:collectionId')) values[':collectionId'] = await things.create('collections', { name: 'Every page' })
    if (modulePages.includes('stocktake/:stocktakeId')) {
      values[':stocktakeId'] = await things.create('stocktake/stocktakes', { name: 'Every page', scope: 'inventory' })
    }
    const visitor = new Visitor(page)
    for (const name of modulePages) {
      const address = name.replace(/:\w+/g, (key) => values[key] ?? key)
      expect(address, 'this test knows a value for each part of the address').not.toContain(':')
      await test.step(name, () => visitor.open(`/app/${address}`))
    }
    // The settings, with the parts that modules add. Each part of the menu is a button.
    for (const address of ['/app/settings', '/app/inventory-settings']) {
      await page.goto(address)
      const parts = page.getByRole('main').getByRole('navigation').getByRole('button')
      await expect(parts.first()).toBeVisible()
      await page.waitForLoadState('networkidle')
      const count = await parts.count()
      expect(count).toBeGreaterThan(3)
      for (let part = 0; part < count; part += 1) {
        await page.goto(address)
        await expect(parts).toHaveCount(count)
        const name = (await parts.nth(part).innerText()).split('\n')[0]
        await test.step(`${address}: ${name}`, () => visitor.check(`${address}: ${name}`, () => parts.nth(part).click()))
      }
    }
  } finally {
    await things.remove()
    await call(page, 'PATCH', '/api/instance-settings/', { enabled_modules: settings.enabled_modules })
  }
})
