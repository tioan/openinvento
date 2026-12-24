import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { Fixtures, selectedInventory } from './api.ts'
import { expectFitsOnBoth, look } from './helpers.ts'

test.skip(!has('modules/reports/index.ts'), 'no reports')

let fixtures: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/areas')
  await expect(page.getByRole('heading', { name: 'Garage', exact: true })).toBeVisible()
  fixtures = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test.afterEach(() => fixtures.remove())

const kind = (page: Page, name: string) => page.getByRole('main').getByRole('group').getByRole('button', { name: t(`reports.incomplete.missing.${name}`) })
const row = (page: Page, name: string) => page.getByRole('main').getByRole('listitem').filter({ hasText: name })

test('list what lacks an image, a category or a location', async ({ page }) => {
  const id = Date.now()
  const [area, box, lost, stored] = [`Report area ${id}`, `Report box ${id}`, `Lost ${id}`, `Stored ${id}`]
  const areaId = await fixtures.entry(area, { type: 'area' })
  const boxId = await fixtures.entry(box, { type: 'box', parent: areaId })
  const category = await fixtures.create('article-categories', { name: `Report category ${id}` })
  await fixtures.entry(lost)
  const storedId = await fixtures.entry(stored, { parent: boxId, category })

  await page.goto('/app/dashboard')
  await page.getByRole('link', { name: t('modules.reports.name'), exact: true }).click()
  await expect(page.getByRole('heading', { name: t('reports.incomplete.title') })).toBeVisible()

  // Everything new has no image. The place of an entry is written from the outside to the inside.
  await expect(kind(page, 'image')).toHaveAttribute('aria-pressed', 'true')
  await expect(row(page, lost)).toBeVisible()
  await expect(row(page, box)).toHaveCount(2)
  await expect(row(page, box).filter({ hasText: t('search.types.box') }).first()).toBeVisible()
  await expect(row(page, stored)).toContainText(`${area} › ${box}`)
  await look(page, 'reports')
  await expectFitsOnBoth(page)

  for (const name of ['category', 'location']) {
    await kind(page, name).click()
    await expect(row(page, lost)).toBeVisible()
    await expect(row(page, stored)).toHaveCount(0)
  }

  await kind(page, 'image').click()
  await row(page, stored).getByRole('link').click()
  await expect(page).toHaveURL(new RegExp(`/app/articles/${storedId}$`))
  await expect(page.getByRole('heading', { name: stored, exact: true, level: 1 })).toBeVisible()
})
