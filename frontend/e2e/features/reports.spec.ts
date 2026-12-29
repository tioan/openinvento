import { expect, test, type Page } from '@playwright/test'
import { day, has, hasText, locale, t, uses } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { button, expectFitsOnBoth, look, runSelectionAction, selectionBar } from './helpers.ts'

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

test.describe('more reports', () => {
  test.skip(!hasText('reports.unused.title'), 'only the report on incomplete entries')

  const open = async (page: Page, report: string) => {
    await page.getByRole('main').getByRole('button', { name: t(`reports.${report}.title`), exact: true }).click()
    await expect(page.getByRole('heading', { name: t(`reports.${report}.title`) })).toBeVisible()
  }

  test('what a report shows stays after a reload and on the way back', async ({ page }) => {
    // The page keeps it in the address since it uses the hook, which another change brought before.
    test.skip(!uses('modules/reports/ReportsPage.tsx', 'useAddressChoice'), 'what a report shows is not part of the address')
    const lost = `Lost ${Date.now()}`
    await fixtures.entry(lost)
    const months = (count: number) => page.getByRole('group', { name: t('reports.unused.period') }).getByRole('button', { name: t('reports.unused.months_other', { count }), exact: true })

    await page.goto('/app/reports')
    await kind(page, 'location').click()
    await expect(page).toHaveURL(/\/app\/reports\?kind=location$/)
    await page.reload()
    await expect(kind(page, 'location')).toHaveAttribute('aria-pressed', 'true')
    await row(page, lost).getByRole('link').click()
    await expect(page.getByRole('heading', { name: lost, exact: true, level: 1 })).toBeVisible()
    await page.goBack()
    await expect(kind(page, 'location')).toHaveAttribute('aria-pressed', 'true')
    await expect(row(page, lost)).toBeVisible()
    await look(page, 'reports-kind')

    // Another report starts without what the one before showed.
    await open(page, 'unused')
    await expect(page).toHaveURL(/\/app\/reports\?report=unused$/)
    await months(6).click()
    await expect(page).toHaveURL(/\/app\/reports\?report=unused&months=6$/)
    await page.reload()
    await expect(months(6)).toHaveAttribute('aria-pressed', 'true')
    await open(page, 'incomplete')
    await expect(page).toHaveURL(/\/app\/reports$/)
    await expect(kind(page, 'image')).toHaveAttribute('aria-pressed', 'true')

    // Choosing added no steps: the way back leads to the page before the reports.
    await page.goBack()
    await expect(page).toHaveURL(/\/app\/areas$/)
  })

  test('what has no label code, also places, and select it', async ({ page }) => {
    const id = Date.now()
    const area = await fixtures.entry(`Attic ${id}`, { type: 'area' })
    const shelf = await fixtures.entry(`Rack ${id}`, { type: 'shelf', parent: area })
    const tag = await fixtures.create('tags', { name: `To label ${id}`, color: '#3366ff' })
    await page.goto('/app/reports')
    await kind(page, 'label_code').click()
    await expect(row(page, `Rack ${id}`)).toContainText(`Attic ${id}`)
    await button(page, 'inventory.selection.start').click()
    await page.getByRole('checkbox', { name: `Attic ${id}`, exact: true }).click()
    // A click on the row selects it too and opens nothing.
    await row(page, `Rack ${id}`).getByText(`Rack ${id}`, { exact: true }).click()
    await expect(selectionBar(page).getByRole('status')).toHaveText(t('inventory.selection.count_other', { count: 2 }))
    await look(page, 'reports-selection')
    await expectFitsOnBoth(page)
    await runSelectionAction(page, t('bulk.tags.action'))
    await page.getByRole('dialog').getByRole('button', { name: t('bulk.tags.add', { name: `To label ${id}` }) }).click()
    await page.getByRole('dialog').locator('button[type=submit]').click()
    await expect(selectionBar(page)).toContainText(t('bulk.changed_other', { count: 2 }))
    const [tagged] = await call(page, 'GET', `/api/entries/?ids=${shelf}`)
    expect(tagged.tag_details.map(({ uuid }: { uuid: string }) => uuid)).toEqual([tag])
  })

  test('possible duplicates, and delete one of them', async ({ page }) => {
    const id = Date.now()
    const code = `SAME-${id}`
    await fixtures.entry(`Marker ${id}`, { barcodes_input: [{ kind: 'other', value: code }] })
    const second = await fixtures.entry(`Text pen ${id}`, { barcodes_input: [{ kind: 'other', value: code }] })
    await fixtures.entry(`Cordless screwdriver ${id}`)
    await fixtures.entry(`screwdriver, cordless ${id}`)
    await fixtures.entry(`Cordless screwdriver ${id + 1}`)
    await page.goto('/app/reports')
    await open(page, 'duplicates')
    await expect(page).toHaveURL(/report=duplicates/)
    const group = (title: string) => page.getByRole('main').locator('div').filter({ has: page.getByRole('heading', { level: 3, name: title, exact: true }) }).last()
    const same = group(t('reports.duplicates.barcode', { code }))
    await expect(same.getByRole('listitem')).toHaveCount(2)
    await expect(row(page, `ordless screwdriver ${id}`)).toHaveCount(1)
    await expect(row(page, `screwdriver, cordless ${id}`)).toHaveCount(1)
    await expect(row(page, `screwdriver ${id + 1}`)).toHaveCount(0)
    await look(page, 'reports-duplicates')
    await expectFitsOnBoth(page)

    await button(page, 'inventory.selection.start').click()
    await page.getByRole('checkbox', { name: `Text pen ${id}`, exact: true }).click()
    await runSelectionAction(page, t('actions.delete'))
    await page.getByRole('dialog').locator('button[type=submit]').click()
    await expect(page.getByRole('heading', { level: 3, name: t('reports.duplicates.barcode', { code }) })).toHaveCount(0)
    await expect(selectionBar(page)).toHaveCount(0)
    await page.reload()
    await expect(row(page, `screwdriver, cordless ${id}`)).toHaveCount(1)
    await fixtures.remove([second])
  })

  test('coming dates in their order', async ({ page }) => {
    const id = Date.now()
    const field = await fixtures.create('category-fields', { label: `Best before ${id}`, field_type: 'date', category: null })
    const due = (days: number) => ({ field_values_input: [{ field, value: day(days), notify_on_date: true }] })
    await fixtures.entry(`Milk ${id}`, due(20))
    await fixtures.entry(`Bread ${id}`, due(2))
    await fixtures.entry(`Honey ${id}`, due(90))
    await page.goto('/app/reports?report=expiring')
    await expect(row(page, String(id))).toHaveCount(2)
    await expect(row(page, String(id)).first()).toContainText(`Bread ${id}`)
    await expect(row(page, `Bread ${id}`)).toContainText(`Best before ${id}: ${new Date(`${day(2)}T00:00`).toLocaleDateString(locale)}`)
    await look(page, 'reports-expiring')
    await expectFitsOnBoth(page)
  })

  test('articles nobody used', async ({ page }) => {
    const id = Date.now()
    await fixtures.entry(`New ${id}`)
    await page.goto('/app/reports?report=unused')
    const period = (count: number) => page.getByRole('group', { name: t('reports.unused.period') }).getByRole('button', { name: t('reports.unused.months_other', { count }), exact: true })
    await expect(period(12)).toHaveAttribute('aria-pressed', 'true')
    // Everything in the sample data was made just now.
    await expect(page.getByText(t('reports.unused.empty'))).toBeVisible()
    await period(3).click()
    await expect(period(3)).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByText(t('reports.unused.empty'))).toBeVisible()
    await expectFitsOnBoth(page)
  })
})
