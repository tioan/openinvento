import { expect, test, type Page } from '@playwright/test'
import { hasText, t } from '../support.ts'
import { addPhotos, button, createArticle, createKit, expectFitsOnPhone, expectNoSidewaysScrolling, hasOne, listText, offerKit, openAsVisitor, photoSection, picture, publicLinkField, salesSettings, takeScreenshot } from './helpers.ts'

test.skip(!hasOne('modules/sales/PublicPhotos.tsx', 'src/components/filtered-list/CardPhotos.tsx'), 'one photo per offer')

const pageSwitch = (page: Page) => page.getByRole('switch', { name: t('sales.public.enable') })

/** With the overview, a click on a card shows all photos as tiles first. */
const hasOverview = hasText('photoViewer.overview')
const tile = (page: Page, name: string, number: number, count: number) => button(page, 'photoViewer.openNumber', { name, number, count })

test.afterEach(async ({ page }) => {
  // The page belongs to the inventory, so it would stay public for the next test.
  await page.goto(salesSettings)
  await expect(pageSwitch(page)).toBeVisible()
  if (await pageSwitch(page).isChecked()) await pageSwitch(page).click()
  await expect(publicLinkField(page)).toHaveCount(0)
})

async function publishSales(page: Page) {
  await page.goto(salesSettings)
  await pageSwitch(page).click()
  await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  await expect(publicLinkField(page)).toBeVisible()
  return publicLinkField(page).inputValue()
}

test('visitors see the photos that members show', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Accordion ${Date.now()}`
  await createArticle(page, name, 1)
  const article = page.url()
  await page.locator('form input[type=file]').first().setInputFiles(await picture(page, 'main.jpg', 'black'))
  await page.locator('button[form=article-details-form]').click()
  await expect(page).not.toHaveURL(article)
  await page.goto(article)

  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
  // The card follows what is added above it, and nothing is shown to buyers at first.
  await addPhotos(page, ['firebrick', 'seagreen', 'royalblue'])
  const toggle = (number: number) => button(page, 'sales.photos.toggle', { number })
  const visible = (count: number) => expect(card.getByText(t('sales.photos.visible', { visible: count, count: 3 }), { exact: true })).toBeVisible()
  await visible(0)
  await toggle(2).click()
  await expect(toggle(2)).toHaveAttribute('aria-pressed', 'true')
  await visible(1)

  const link = await publishSales(page)
  const visitor = await openAsVisitor(browser, link)
  const photos = visitor.getByRole('button', { name: t(listText('openPhotos_other'), { name, count: 2 }), exact: true })
  const small = photos.getByRole('presentation').or(photos.locator('img'))
  await expect(small).toHaveCount(1)
  await expect(small).toHaveJSProperty('naturalWidth', 480)
  await expect(small).not.toHaveAttribute('src', /keep/)
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)
  await photos.focus()
  await visitor.keyboard.press('Enter')
  const viewer = visitor.getByRole('dialog')
  if (hasOverview) {
    await tile(visitor, name, 1, 2).focus()
    await visitor.keyboard.press('Enter')
    await expect(button(visitor, 'photoViewer.overview')).toBeFocused()
  }
  await expect(viewer.getByText(t('photoViewer.position', { number: 1, count: 2 }), { exact: true })).toBeVisible()
  await expect(viewer.getByRole('img', { name })).toHaveJSProperty('naturalWidth', 1200)
  if (!hasOverview) await expect(button(visitor, 'photoViewer.close')).toBeFocused()
  await visitor.keyboard.press('ArrowRight')
  await expect(viewer.getByText(t('photoViewer.position', { number: 2, count: 2 }), { exact: true })).toBeVisible()
  await takeScreenshot(visitor)
  await visitor.keyboard.press('Escape')
  if (hasOverview) {
    // Back to the photo that was open last, then out.
    await expect(tile(visitor, name, 2, 2)).toBeFocused()
    await visitor.keyboard.press('Escape')
  }
  await expect(viewer).toHaveCount(0)
  await expect(photos).toBeFocused()

  // The browser keeps photos only once the visitor wants it, also after a reload.
  const keep = visitor.getByRole('switch', { name: t('sales.public.keepPhotos') })
  await expect(keep).not.toBeChecked()
  const [kept] = await Promise.all([visitor.waitForResponse((response) => response.url().includes('keep=1')), keep.click()])
  expect(kept.headers()['cache-control']).toBe('private, max-age=604800')
  await visitor.reload()
  await expect(keep).toBeChecked()
  await expect(small).toHaveAttribute('src', /keep=1/)
  await keep.click()
  await expect(small).not.toHaveAttribute('src', /keep/)

  // Off sale and on again: nothing happens to the photos.
  await page.goto(article)
  await button(page, 'sales.photos.showAll').click()
  await visible(3)
  await visitor.reload()
  await expect(button(visitor, listText('openPhotos_other'), { name, count: 4 })).toBeVisible()
  await button(page, 'sales.photos.hideAll').click()
  await visible(0)
  await visitor.reload()
  await expect(button(visitor, listText('openPhotos_one'), { name, count: 1 })).toBeVisible()
  await expect(photoSection(page).getByRole('listitem')).toHaveCount(3)
})

test('a kit shows the photos of its articles, and a finger moves between them', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Easel ${Date.now()}`
  const { clamp } = await createKit(page, name)
  await offerKit(page, name)
  await page.locator('section[aria-labelledby=sales-kits]').getByRole('link', { name: clamp }).click()
  await expect(page.locator('#sales-kits')).toHaveCount(0)
  await addPhotos(page, ['firebrick', 'seagreen'])
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
  await button(page, 'sales.photos.showAll').click()
  await expect(button(page, 'sales.photos.showAll')).toBeDisabled()
  // Not in the other test: a page with an image is too wide, see known-issues.spec.ts.
  await expectFitsOnPhone(page)

  const visitor = await openAsVisitor(browser, await publishSales(page))
  await button(visitor, listText('openPhotos_other'), { name, count: 2 }).click()
  if (hasOverview) {
    // The kit has no photo of its own, so each tile says from which article it is.
    await expect(visitor.getByRole('dialog').getByText(clamp, { exact: true })).toHaveCount(2)
    await visitor.waitForTimeout(200)
    await takeScreenshot(visitor)
    await tile(visitor, clamp, 1, 2).click()
  }
  const viewer = visitor.getByRole('dialog')
  const position = (number: number) => viewer.getByText(t('photoViewer.position', { number, count: 2 }), { exact: true })
  await expect(position(1)).toBeVisible()
  const swipe = (from: number, to: number) => viewer.evaluate((element, [start, end]) => {
    const touch = (x: number) => new Touch({ identifier: 1, target: element, clientX: x, clientY: 400 })
    element.dispatchEvent(new TouchEvent('touchstart', { bubbles: true, touches: [touch(start)], changedTouches: [touch(start)] }))
    element.dispatchEvent(new TouchEvent('touchend', { bubbles: true, touches: [], changedTouches: [touch(end)] }))
  }, [from, to] as const)
  await swipe(300, 100)
  await expect(position(2)).toBeVisible()
  await swipe(100, 300)
  await expect(position(1)).toBeVisible()
  await swipe(200, 220)
  await expect(position(1)).toBeVisible()
  await button(visitor, 'photoViewer.close').click()
  await expect(viewer).toHaveCount(0)
})
