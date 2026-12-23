import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { addPhotos, button, createArticle, expectFitsOnPhone, expectNoSidewaysScrolling, openAsVisitor, picture, takeScreenshot } from './helpers.ts'

test.skip(!has('modules/publicpage/PublicPagePhotos.tsx'), 'only the main photo on the public contact page')

/** The address behind the QR code of the open article. */
async function scanAddress(page: Page) {
  const uuid = new URL(page.url()).pathname.split('/').filter(Boolean).pop()!
  const entry = await (await page.request.get(`/api/entries/${uuid}/`)).json()
  const inventories = await (await page.request.get('/api/inventories/')).json()
  const inventory = (inventories.results ?? inventories).find((item: { uuid: string }) => item.uuid === (entry.inventory?.uuid ?? entry.inventory))
  return `/i/${inventory.identifier}/${entry.identifier}`
}

test('a box has no further photos to choose', async ({ page }) => {
  const entries = await (await page.request.get('/api/entries/?type=box')).json()
  const box = (entries.results ?? entries).find((entry: { type: string }) => entry.type === 'box')
  await page.goto(`/app/boxes/${box.uuid}`)
  const card = page.locator('section[aria-labelledby^=publicpage-]')
  await card.getByRole('switch').click()
  const photo = card.getByRole('checkbox', { name: t('publicpage.card.showPhoto') })
  await photo.click()
  await expect(photo).toBeChecked()
  await expect(photo).toBeEnabled()
  await page.waitForLoadState('networkidle')
  await expect(card.getByRole('alert')).toHaveCount(0)
})

test('the cards of the contact page and of sales show the same choice', async ({ page }) => {
  test.skip(!has('modules/sales/OfferPhotos.tsx'), 'no sales')
  await createArticle(page, `Oboe ${Date.now()}`, 1)
  const contact = page.locator('section[aria-labelledby^=publicpage-]')
  await contact.getByRole('switch').click()
  await contact.getByRole('checkbox', { name: t('publicpage.card.showPhoto') }).click()
  const sales = page.locator('section[aria-labelledby^=sales-]')
  await sales.getByRole('switch').click()
  await sales.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()
  await addPhotos(page, ['firebrick'])
  const [forVisitors, forBuyers] = ['publicPhotos.toggle', 'sales.photos.toggle'].map((key) => button(page, key, { number: 1 }))
  await forVisitors.click()
  await expect(forBuyers).toHaveAttribute('aria-pressed', 'true')
  await forBuyers.click()
  await expect(forVisitors).toHaveAttribute('aria-pressed', 'false')
})

test('people who scan an article see the photos that members show', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Tuba ${Date.now()}`
  await createArticle(page, name, 1)
  const article = page.url()
  const address = await scanAddress(page)
  const card = page.locator('section[aria-labelledby^=publicpage-]')
  await card.getByRole('switch').click()
  await expect(card.getByRole('switch')).toBeChecked()

  await addPhotos(page, ['firebrick', 'seagreen', 'royalblue'])
  // The choice only appears together with the photo on the page.
  const picker = card.getByRole('group', { name: t('publicPhotos.title'), exact: true })
  await expect(picker).toHaveCount(0)
  await card.getByRole('checkbox', { name: t('publicpage.card.showPhoto') }).click()
  const visible = (count: number) => expect(picker.getByText(t('publicPhotos.visible', { visible: count, count: 3 }), { exact: true })).toBeVisible()
  await visible(0)
  const photos = (visitor: Page) => visitor.getByRole('button', { name: t('publicpage.view.openPhotos_other', { count: 2 }), exact: true })

  const visitor = await openAsVisitor(browser, address)
  await expect(visitor.getByText(name)).toBeVisible()
  await expect(visitor.getByRole('img')).toHaveCount(0)

  // Without a main photo, the first public one takes its place.
  for (const number of [1, 3]) {
    const toggle = button(page, 'publicPhotos.toggle', { number })
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-pressed', 'true')
  }
  await visible(2)
  await expectFitsOnPhone(page)
  await visitor.reload()
  await expect(photos(visitor).getByRole('img')).toHaveJSProperty('naturalWidth', 1200)
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)

  await photos(visitor).focus()
  await visitor.keyboard.press('Enter')
  const viewer = visitor.getByRole('dialog')
  // Several photos open as tiles first.
  const overview = has('src/components/filtered-list/photo-url.ts')
  if (overview) {
    const tiles = viewer.getByRole('listitem').getByRole('button')
    await expect(tiles).toHaveCount(2)
    for (const index of [0, 1]) await expect(tiles.nth(index).locator('img')).toHaveJSProperty('naturalWidth', 480)
    await takeScreenshot(visitor)
    await tiles.first().click()
  }
  const position = (number: number, count: number) => viewer.getByText(t('photoViewer.position', { number, count }), { exact: true })
  await expect(position(1, 2)).toBeVisible()
  // The keys work once the focus has moved into the viewer, a moment after it is visible.
  if (!overview) await expect(button(visitor, 'photoViewer.close')).toBeFocused()
  await visitor.keyboard.press('ArrowRight')
  await expect(position(2, 2)).toBeVisible()
  await expect(viewer.getByRole('img')).toHaveJSProperty('naturalWidth', 1200)
  await button(visitor, 'photoViewer.next').click()
  await expect(position(1, 2)).toBeVisible()
  await takeScreenshot(visitor)
  await visitor.keyboard.press('Escape')
  if (overview) {
    await expect(viewer.getByRole('listitem')).toHaveCount(2)
    await visitor.keyboard.press('Escape')
  }
  await expect(viewer).toHaveCount(0)

  // A single one opens in full size at once.
  if (overview) {
    await button(page, 'publicPhotos.toggle', { number: 3 }).click()
    await visible(1)
    await visitor.reload()
    await button(visitor, 'publicpage.view.openPhotos_one', { count: 1 }).click()
    await expect(viewer.getByRole('img')).toHaveJSProperty('naturalWidth', 1200)
    await expect(viewer.getByRole('listitem')).toHaveCount(0)
    await visitor.keyboard.press('Escape')
    await expect(viewer).toHaveCount(0)
    await button(page, 'publicPhotos.toggle', { number: 3 }).click()
    await visible(2)
  }

  // With a main photo, that one comes first.
  await page.locator('form input[type=file]').first().setInputFiles(await picture(page, 'main.jpg', 'black', 1000, 750))
  await page.locator('button[form=article-details-form]').click()
  await expect(page).not.toHaveURL(article)
  await visitor.reload()
  const all = visitor.getByRole('button', { name: t('publicpage.view.openPhotos_other', { count: 3 }), exact: true })
  await expect(all.getByRole('img')).toHaveJSProperty('naturalWidth', 1000)
  expect(await visitor.content()).not.toContain(new URL(article).pathname.split('/').pop())

  // Hiding the photo of the article hides all of them.
  await page.goto(article)
  await card.getByRole('checkbox', { name: t('publicpage.card.showPhoto') }).click()
  await expect(picker).toHaveCount(0)
  await visitor.reload()
  await expect(visitor.getByText(name)).toBeVisible()
  await expect(visitor.getByRole('img')).toHaveCount(0)
})
