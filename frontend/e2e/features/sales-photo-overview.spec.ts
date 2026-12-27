import { expect, test, type Page } from '@playwright/test'
import { hasText, t } from '../support.ts'
import { addPhotos, button, createArticle, expectNoSidewaysScrolling, listText, openAsVisitor, publicLinkField, salesSettings, takeScreenshot } from './helpers.ts'

test.skip(!hasText('photoViewer.overview'), 'no overview of the photos')

const pageSwitch = (page: Page) => page.getByRole('switch', { name: t('sales.public.enable') })

test.afterEach(async ({ page }) => {
  await page.goto(salesSettings)
  await expect(pageSwitch(page)).toBeVisible()
  if (await pageSwitch(page).isChecked()) await pageSwitch(page).click()
  await expect(publicLinkField(page)).toHaveCount(0)
})

/** An article for sale, with one photo for each color that buyers may see. */
async function offerWithPhotos(page: Page, name: string, colors: string[]) {
  await createArticle(page, name, 1)
  await addPhotos(page, colors)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()
  await button(page, 'sales.photos.showAll').click()
  await expect(button(page, 'sales.photos.showAll')).toBeDisabled()
}

test('several photos open as tiles, a single one in full size', async ({ page, browser }) => {
  test.setTimeout(90_000)
  const several = `Bassoon ${Date.now()}`
  const single = `Triangle ${Date.now()}`
  const colors = ['firebrick', 'seagreen', 'royalblue', 'goldenrod', 'slategray', 'orchid', 'teal', 'sienna', 'olive', 'navy', 'salmon', 'indigo', 'peru', 'plum', 'tan']
  await offerWithPhotos(page, several, colors)
  await offerWithPhotos(page, single, ['firebrick'])
  await page.goto(salesSettings)
  await pageSwitch(page).click()
  await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  await expect(publicLinkField(page)).toBeVisible()

  const visitor = await openAsVisitor(browser, await publicLinkField(page).inputValue())
  const count = colors.length
  const requests: string[] = []
  visitor.on('request', (request) => { if (/\/photos\//.test(request.url())) requests.push(request.url()) })
  const card = button(visitor, listText('openPhotos_other'), { name: several, count })
  await card.click()
  const viewer = visitor.getByRole('dialog', { name: several, exact: true })
  const tiles = viewer.getByRole('listitem').getByRole('button')
  const tile = (number: number) => button(visitor, 'photoViewer.openNumber', { name: several, number, count })
  await expect(tiles).toHaveCount(count)
  await expect(tile(1).locator('img')).toHaveJSProperty('naturalWidth', 480)
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)
  // Only small versions so far.
  expect(requests.filter((url) => !url.includes('small=1'))).toEqual([])

  // The last one is reached by scrolling, and the way back leads to the photo that was open last.
  await tile(count).scrollIntoViewIfNeeded()
  await tile(count).click()
  const position = (number: number) => visitor.getByRole('dialog').getByText(t('photoViewer.position', { number, count }), { exact: true })
  await expect(position(count)).toBeVisible()
  await expect(visitor.getByRole('dialog').getByRole('img', { name: several })).toHaveJSProperty('naturalWidth', 1200)
  await expect(tiles).toHaveCount(0)
  await takeScreenshot(visitor)
  await visitor.keyboard.press('ArrowLeft')
  await expect(position(count - 1)).toBeVisible()
  await button(visitor, 'photoViewer.next').click()
  await button(visitor, 'photoViewer.next').click()
  await expect(position(1)).toBeVisible()
  const before = requests.filter((url) => url.includes('small=1')).length
  await button(visitor, 'photoViewer.overview').click()
  await expect(tile(1)).toBeFocused()
  await expect(tile(1)).toBeInViewport()
  await tile(3).click()
  await expect(position(3)).toBeVisible()
  // The tiles were not loaded again.
  expect(requests.filter((url) => url.includes('small=1'))).toHaveLength(before)

  // Close leaves the overview too, from a photo as well as from the tiles.
  await button(visitor, 'photoViewer.close').click()
  await expect(visitor.getByRole('dialog')).toHaveCount(0)
  await expect(card).toBeFocused()
  await card.click()
  await expect(tiles).toHaveCount(count)
  await button(visitor, 'photoViewer.close').click()
  await expect(visitor.getByRole('dialog')).toHaveCount(0)

  // One photo needs no overview.
  await button(visitor, listText('openPhotos_one'), { name: single, count: 1 }).click()
  await expect(visitor.getByRole('dialog').getByRole('img', { name: single })).toHaveJSProperty('naturalWidth', 1200)
  await expect(button(visitor, 'photoViewer.overview')).toHaveCount(0)
  await visitor.keyboard.press('Escape')
  await expect(visitor.getByRole('dialog')).toHaveCount(0)

  await visitor.setViewportSize({ width: 1280, height: 800 })
  await card.click()
  await expect(tiles).toHaveCount(count)
  await expect(tile(count)).toBeInViewport()
})
