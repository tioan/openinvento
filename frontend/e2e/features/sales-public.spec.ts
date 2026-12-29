import { expect, test, type Page } from '@playwright/test'
import { has, t } from '../support.ts'
import { answerQuestions, button, createArticle, createKit, expectFitsOnPhone, expectNoSidewaysScrolling, look, offerKit, offerNote, openAsVisitor, openEditor, publicLinkField, salesSettings, takeScreenshot } from './helpers.ts'

test.skip(!has('modules/sales/PublicSalesPage.tsx'), 'no public sales page')

const pageSwitch = (page: Page) => page.getByRole('switch', { name: t('sales.public.enable') })

async function publishSales(page: Page) {
  await page.goto(salesSettings)
  await pageSwitch(page).click()
  await expectFitsOnPhone(page)
  await page.getByRole('dialog').getByRole('button', { name: t('sales.public.confirm'), exact: true }).click()
  await expect(publicLinkField(page)).toBeVisible()
  return publicLinkField(page).inputValue()
}

test.afterEach(async ({ page }) => {
  // The page belongs to the inventory, so it would stay public for the next test.
  await page.unrouteAll({ behavior: 'wait' })
  await page.goto(salesSettings)
  await expect(pageSwitch(page)).toBeVisible()
  if (await pageSwitch(page).isChecked()) await pageSwitch(page).click()
  await expect(publicLinkField(page)).toHaveCount(0)
})

test('visitors see what is for sale until the page is private', async ({ page, browser }) => {
  test.setTimeout(60_000)
  const name = `Easel ${Date.now()}`
  const { clamp, saw } = await createKit(page, name)
  await offerKit(page, name)
  await page.locator('section[aria-labelledby=sales-kits]').getByRole('link', { name: clamp }).click()
  // The old page stays until the new one is ready.
  await expect(page.locator('#sales-kits')).toHaveCount(0)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await offerNote(card).fill('Hardly used')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()

  const link = await publishSales(page)
  const text = t('sales.public.description')
  await (await openEditor(page, page.getByRole('textbox', { name: text, exact: true }), text)).fill('Pick up on Tuesday evening')
  await button(page, 'sales.public.saveDescription').click()
  await expect(button(page, 'sales.public.saveDescription')).toBeDisabled()
  await expectFitsOnPhone(page)

  const visitor = await openAsVisitor(browser, link)
  await expect(visitor.getByText('Pick up on Tuesday evening')).toBeVisible()
  const kit = visitor.getByRole('listitem').filter({ has: visitor.getByRole('heading', { name, exact: true }) })
  const article = visitor.getByRole('listitem').filter({ has: visitor.getByRole('heading', { name: clamp, exact: true }) })
  await expect(kit).toContainText(t('sales.public.state.available'))
  // The saw is in the kit, but not for sale on its own.
  await expect(kit).toContainText(saw)
  await expect(visitor.getByRole('heading', { name: saw })).toHaveCount(0)
  await expect(article).toContainText('Hardly used')
  await expect(article).toContainText(t('sales.giveAway'))
  await expect(visitor.locator('meta[name=robots]')).toHaveAttribute('content', 'noindex')
  await expectNoSidewaysScrolling(visitor)
  await takeScreenshot(visitor)
  await article.getByRole('link', { name, exact: true }).click()
  await expect(kit).toBeInViewport()
  await kit.getByRole('link', { name: clamp }).click()
  await expect(article).toBeInViewport()

  // Holding everything reserves it. The note stays inside the app.
  await page.goto('/app/sales')
  const listed = page.locator('section[aria-labelledby=sales-offers] > ul > li').filter({ hasText: clamp })
  await listed.getByRole('button').nth(1).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('spinbutton').fill('6')
  await dialog.getByRole('textbox').fill('For Robin')
  await dialog.locator('button[type=submit]').click()
  await expect(listed).toContainText('For Robin')
  await visitor.reload()
  await expect(article).toContainText(t('sales.public.state.reserved'))
  await expect(visitor.getByText('Robin')).toHaveCount(0)

  // A new link replaces the old one, and a private page looks like one that never existed.
  await page.goto(salesSettings)
  await answerQuestions(page)
  await button(page, 'publicLink.newLink').click()
  await look(page, 'question-new-link')
  await expect(publicLinkField(page)).not.toHaveValue(link)
  await visitor.reload()
  await expect(visitor.getByRole('heading', { name: t('sales.public.notFound') })).toBeVisible()
  await visitor.goto(await publicLinkField(page).inputValue())
  await expect(kit).toBeVisible()
  await pageSwitch(page).click()
  await expect(publicLinkField(page)).toHaveCount(0)
  await visitor.reload()
  await expect(visitor.getByRole('heading', { name: t('sales.public.notFound') })).toBeVisible()
  await expectNoSidewaysScrolling(visitor)
})

test('the card of an article says that its offer is public', async ({ page }) => {
  await publishSales(page)
  await createArticle(page, `Vase ${Date.now()}`, 1)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await expect(card).toContainText(t('sales.publicHint'))
  await expectFitsOnPhone(page)
})

test('members who may not offer only look', async ({ page }) => {
  const name = `Trunk ${Date.now()}`
  await createArticle(page, name, 1)
  const card = page.locator('section[aria-labelledby^=sales-]')
  await card.getByRole('switch').click()
  await card.locator('select').first().selectOption('free')
  await button(page, 'sales.save').click()
  await expect(button(page, 'sales.save')).toBeDisabled()

  // The tests have only one account, so change what the server says about it.
  await page.route(/\/api\/sales\/entries\/[^/]+\/$/, async (route) => {
    const response = await route.fetch()
    await route.fulfill({ response, json: { ...await response.json(), is_public: true, can_offer: false } })
  })
  await page.route(/\/api\/sales\/inventories\/[^/]+\/$/, async (route) => {
    const response = await route.fetch()
    await route.fulfill({
      response,
      json: {
        ...await response.json(),
        is_public: true,
        public_token: 'token',
        owner: { uuid: '0', name: 'Kim' },
        permissions: { is_owner: false, can_manage: false, can_offer: false, can_take_over: false },
      },
    })
  })
  await page.reload()
  await expect(card).toContainText(t('sales.cantOffer'))
  await expect(card).toContainText(t('sales.offeredFor', { price: t('sales.giveAway') }))
  await expect(card.getByRole('switch')).toHaveCount(0)
  await expect(card.getByRole('button')).toHaveCount(0)
  await expectFitsOnPhone(page)

  await page.goto('/app/sales')
  const offer = page.locator('section[aria-labelledby=sales-offers] > ul > li').filter({ hasText: name })
  await expect(offer).toBeVisible()
  await expect(offer.getByRole('button')).toHaveCount(0)
  await expect(page.getByRole('main')).toContainText(t('sales.cantOfferOwner', { name: 'Kim' }))
  await page.goto(salesSettings)
  await expect(publicLinkField(page)).toBeVisible()
  await expect(pageSwitch(page)).toHaveCount(0)
  await expectFitsOnPhone(page)
})
