import { expect, test, type Browser, type Locator, type Page } from '@playwright/test'
import { day, has, hasText, locale, t } from '../support.ts'
import { Fixtures, call, selectedInventory } from './api.ts'
import { answerIfAsked, answerQuestions, button, expectFitsOnBoth, expectNoSidewaysScrolling, look } from './helpers.ts'

test.skip(!has('src/components/avatar.tsx'), 'no profile pictures')

const text = (key: string) => t(`settings.picture.${key}`)
const avatar = (place: Page | Locator) => place.locator('[data-slot=avatar]')
const own = (page: Page) => avatar(page.getByRole('main')).first()
const inSidebar = (page: Page) => page.locator('[data-slot=sidebar] img[data-slot=avatar]')
const cropArea = (page: Page) => page.getByRole('img', { name: text('cropArea') })

let things: Fixtures

test.beforeEach(async ({ page }) => {
  await page.goto('/app/dashboard')
  things = new Fixtures(page, (await selectedInventory(page)).uuid)
})

test.afterEach(async ({ page }) => {
  await call(page, 'DELETE', '/api/me/image/')
  await things.remove()
})

/** A picture that is red on the left and blue on the right. */
async function twoColors(page: Page, type = 'image/jpeg', width = 1200, height = 600) {
  const base64 = await page.evaluate(([mimeType, w, h]) => {
    const canvas = Object.assign(document.createElement('canvas'), { width: w, height: h })
    const context = canvas.getContext('2d')!
    context.fillStyle = 'red'
    context.fillRect(0, 0, w / 2, h)
    context.fillStyle = 'blue'
    context.fillRect(w / 2, 0, w / 2, h)
    return canvas.toDataURL(mimeType).split(',')[1]
  }, [type, width, height] as const)
  return { name: 'me.jpg', mimeType: type, buffer: Buffer.from(base64, 'base64') }
}

/** The colors in the middle of the left and of the right edge of a canvas or picture: "red blue". */
const colors = (shown: Locator) => shown.evaluate((element) => {
  const source = element as HTMLImageElement | HTMLCanvasElement
  const [width, height] = source instanceof HTMLImageElement ? [source.naturalWidth, source.naturalHeight] : [source.width, source.height]
  const canvas = Object.assign(document.createElement('canvas'), { width, height })
  const context = canvas.getContext('2d')!
  context.drawImage(source, 0, 0)
  return [5, width - 6].map((x) => {
    const [red, , blue, opacity] = context.getImageData(x, height / 2, 1, 1).data
    if (!opacity) return 'empty'
    return red > blue ? 'red' : 'blue'
  }).join(' ')
})

async function choose(page: Page, file: { name: string; mimeType: string; buffer: Buffer }) {
  await page.getByLabel(text('choose'), { exact: true }).and(page.locator('input')).setInputFiles(file)
}

async function openSettings(page: Page) {
  await page.goto('/app/settings')
  await page.getByRole('navigation', { name: t('settings.userTab') }).getByRole('button', { name: new RegExp(t('settings.personalAccount')) }).click()
  await expect(page.getByText(text('title'), { exact: true })).toBeVisible()
}

/** Upload one without the page. Returns its address. */
async function upload(page: Page) {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const { buffer } = await twoColors(page)
  const answer = await page.request.put('/api/me/image/', {
    multipart: { image: { name: 'me.jpg', mimeType: 'image/jpeg', buffer } }, headers: { 'X-CSRFToken': token, Referer: page.url() },
  })
  expect(answer.ok(), await answer.text()).toBe(true)
  return (await answer.json()).image as string
}

/** A new member of the inventory, signed in on a computer of their own. */
async function openAsMember(browser: Browser, page: Page, name: string, joins = true) {
  const username = `picture-${Date.now()}`
  const password = 'a-password-only-for-the-ui-tests'
  const { uuid } = await call(page, 'POST', '/api/users/', { username, name, password })
  // Without roles for members, the server ignores the role.
  if (joins) await call(page, 'POST', `/api/inventories/${things.inventory}/members/`, { user_uuid: uuid, role: 'admin' })
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, locale })
  const member = await context.newPage()
  await member.goto('/')
  await member.locator('#identifier').fill(username)
  await member.locator('#password').fill(password)
  await member.locator('button[type=submit]').click()
  await expect(member).toHaveURL(/\/app\/dashboard$|\/auth\/reset$/)
  if (member.url().endsWith('/auth/reset')) {
    await member.locator('#new-password').fill(`${password}-2`)
    await member.locator('#confirm-password').fill(`${password}-2`)
    await member.locator('button[type=submit]').click()
    await expect(member).toHaveURL(/\/app\/dashboard$/)
  }
  return { member, uuid, username, close: async () => { await context.close(); await call(page, 'DELETE', `/api/users/${uuid}/`) } }
}

test('choose, move and zoom a picture, replace it and remove it', async ({ page }) => {
  await openSettings(page)
  // Without a picture: initials, and the logo in the sidebar.
  await expect(own(page)).toHaveText(/^\p{L}{1,2}$/u)
  await expect(inSidebar(page)).toHaveCount(0)
  await expect(button(page, 'settings.picture.remove')).toHaveCount(0)
  await look(page, 'picture-initials')

  await choose(page, await twoColors(page))
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect.poll(() => colors(cropArea(page))).toBe('red blue')
  await look(page, 'picture-crop')
  await expectNoSidewaysScrolling(page)
  // Dragged to the right by more than there is: it stops at the edge of the picture.
  const box = (await cropArea(page).boundingBox())!
  await page.mouse.move(box.x + 20, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width - 5, box.y + box.height / 2, { steps: 5 })
  await page.mouse.up()
  await expect.poll(() => colors(cropArea(page))).toBe('red red')
  await button(page, 'settings.picture.use').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(own(page)).toHaveAttribute('src', /\/media\/profile_images\//)
  await expect.poll(() => colors(own(page))).toBe('red red')
  // At once in the sidebar too, and still there after loading the page again.
  await expect(inSidebar(page)).toBeVisible()
  await expectFitsOnBoth(page)
  await look(page, 'picture-settings')
  await openSettings(page)
  await expect(inSidebar(page)).toBeVisible()

  // The initials stand there until the page has loaded the account.
  await expect(own(page)).toHaveAttribute('src', /\/media\/profile_images\//)
  const first = await own(page).getAttribute('src')
  await expect(button(page, 'settings.picture.replace')).toBeVisible()
  await choose(page, await twoColors(page, 'image/png'))
  await button(page, 'settings.picture.use').click()
  await expect(own(page)).not.toHaveAttribute('src', first!)
  await expect.poll(() => colors(own(page))).toBe('red blue')
  expect((await page.request.get(first!)).status()).toBe(404)

  // Cancelled, the picture stays.
  const kept = await answerIfAsked(page, 'settings.picture.removeQuestion.title', { accept: false })
  if (hasText('settings.picture.removeQuestion.title')) {
    await button(page, 'settings.picture.remove').click()
    await look(page, 'question-picture')
    await expect(button(page, 'settings.picture.remove')).toBeVisible()
    expect(kept).toHaveLength(1)
    expect(kept[0]).toContain(t('settings.picture.removeQuestion.title'))
    expect(kept[0]).toContain(t('settings.picture.removeQuestion.text'))
    await expect.poll(() => colors(own(page))).toBe('red blue')
  }
  await answerIfAsked(page, 'settings.picture.removeQuestion.title')
  await button(page, 'settings.picture.remove').click()
  await expect(own(page)).toHaveText(/^\p{L}{1,2}$/u)
  await expect(inSidebar(page)).toHaveCount(0)
})

test('the part of the picture with the keyboard alone', async ({ page }) => {
  await openSettings(page)
  await choose(page, await twoColors(page))
  await expect.poll(() => colors(cropArea(page))).toBe('red blue')
  await cropArea(page).focus()
  for (let step = 0; step < 12; step += 1) await page.keyboard.press('ArrowLeft')
  await expect.poll(() => colors(cropArea(page))).toBe('blue blue')
  const zoom = page.getByRole('slider', { name: text('zoom') })
  await expect(zoom).toHaveValue('1')
  await page.keyboard.press('+')
  await page.keyboard.press('+')
  await expect(zoom).toHaveValue('1.2')
  await page.keyboard.press('-')
  await expect(zoom).toHaveValue('1.1')
  await zoom.focus()
  await page.keyboard.press('End')
  await expect(zoom).toHaveValue('5')
  // Escape leaves everything as it was.
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(own(page)).toHaveText(/^\p{L}{1,2}$/u)
  expect((await call(page, 'GET', '/api/me/')).user.image).toBeNull()
})

test('files that are no pictures, and an error of the server', async ({ page }) => {
  await openSettings(page)
  await choose(page, { name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('notes') })
  await expect(page.getByText(t('imageUpload.formatError'))).toBeVisible()
  await choose(page, { name: 'broken.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('broken') })
  await expect(page.getByText(t('imageUpload.processError'))).toBeVisible()
  await page.route('**/api/me/image/', (route) => route.request().method() === 'PUT' ? route.fulfill({ status: 500, body: '' }) : route.continue())
  await choose(page, await twoColors(page))
  await button(page, 'settings.picture.use').click()
  // The dialog stays open, so that nobody has to choose the part again.
  await expect(page.getByRole('dialog').getByRole('alert')).toBeVisible()
  await page.unroute('**/api/me/image/')
  await button(page, 'settings.picture.use').click()
  await expect(own(page)).toHaveAttribute('src', /profile_images/)
})

test('other members see it next to the name, everybody else does not', async ({ browser, page }) => {
  const image = await upload(page)
  const { name, username } = (await call(page, 'GET', '/api/me/')).user
  const lamp = await things.entry('Picture lamp')
  const picture = (place: Locator) => place.locator(`img[src$="${image}"]`)
  const { member, close } = await openAsMember(browser, page, 'Robin Reader')
  try {
    await member.goto('/app/inventory-settings/members')
    const row = member.getByRole('row').filter({ hasText: name || username }).first()
    await expect(picture(row)).toBeVisible()
    await expect(avatar(member.getByRole('row').filter({ hasText: 'Robin Reader' }))).toHaveText('RR')
    await expectFitsOnBoth(member)
    await look(member, 'picture-members')

    await call(member, 'PATCH', `/api/entries/${lamp}/`, { name: 'Picture lantern' })
    await member.goto('/app/inventory-settings/history')
    const rows = member.getByRole('main').getByRole('listitem')
    await expect(avatar(rows.filter({ hasText: 'Robin Reader' }).first())).toHaveText('RR')
    await expect(picture(rows.filter({ hasText: t('history.kinds.entry_created') }).first())).toBeVisible()
    await look(member, 'picture-history')
    expect((await member.request.get(image)).status()).toBe(200)
  } finally {
    await close()
  }
  const stranger = await openAsMember(browser, page, 'Sam Stranger', false)
  try {
    expect((await stranger.member.request.get(image)).status()).toBe(404)
  } finally {
    await stranger.close()
  }
})

test('in the calendar only together with the name', async ({ browser, page }) => {
  test.skip(!has('modules/loans/CalendarPage.tsx'), 'no calendar')
  const image = await upload(page)
  const pump = await things.entry('Picture pump', { quantity: 1 })
  await call(page, 'POST', '/api/loans/reservations/', { entry: pump, quantity: 1, starts_on: day(0), ends_on: day(1) })
  const { member, close } = await openAsMember(browser, page, 'Robin Reader')
  const settings = `/api/loans/settings/${things.inventory}/`
  try {
    await member.goto('/app/loans/calendar')
    const item = member.locator('section p').filter({ hasText: 'Picture pump' })
    await expect(item).toBeVisible()
    await expect(avatar(member.getByRole('main'))).toHaveCount(0)
    await call(page, 'PATCH', settings, { show_names: true })
    await member.reload()
    await expect(item).toBeVisible()
    await expect(member.getByRole('main').locator(`img[src$="${image}"]`).first()).toBeVisible()
    await expectFitsOnBoth(member)
    await look(member, 'picture-calendar')
  } finally {
    await call(page, 'PATCH', settings, { show_names: false })
    await close()
  }
})

test('an administrator removes the picture of somebody else', async ({ browser, page }) => {
  const { member, username, close } = await openAsMember(browser, page, 'Robin Reader')
  try {
    await upload(member)
    // Clicks in the window behind sometimes hang.
    await page.bringToFront()
    await page.goto('/app/settings')
    await page.getByRole('button', { name: new RegExp(t('settings.admin.userManagement')) }).click()
    const row = page.getByRole('row').filter({ hasText: username })
    await expect(row.locator('img[data-slot=avatar]')).toBeVisible()
    await look(page, 'picture-users')
    await row.getByRole('button', { name: t('settings.admin.editUser') }).click()
    await answerQuestions(page)
    await button(page, 'settings.picture.remove').click()
    await expect(avatar(row)).toHaveText('RR')
    await expect(button(page, 'settings.picture.remove')).toHaveCount(0)
    expect((await call(member, 'GET', '/api/me/')).user.image).toBeNull()
  } finally {
    await close()
  }
})

test('initials take the place of a picture that can not be loaded', async ({ page }) => {
  await upload(page)
  await page.route('**/media/profile_images/**', (route) => route.abort())
  await openSettings(page)
  await expect(own(page)).toHaveText(/^\p{L}{1,2}$/u)
})

test('changes of pieces show up in the history', async ({ page }) => {
  test.skip(!hasText('history.pieceRecorded'), 'pieces are not recorded')
  const radio = await things.entry('Picture radio', { quantity: 2 })
  const pieces = `/api/entries/${radio}/pieces/`
  const { pieces: [first] } = await call(page, 'POST', pieces, { pieces: [{ serial_number: 'SN-1' }, { note: 'blue sticker' }] })
  await call(page, 'PATCH', `/api/pieces/${first.uuid}/`, { serial_number: 'SN-2', note: 'scratched' })
  await call(page, 'POST', `/api/pieces/${first.uuid}/gone/`, { change_stock: false })
  await call(page, 'POST', `/api/pieces/${first.uuid}/back/`, { change_stock: false })
  await call(page, 'DELETE', `/api/pieces/${first.uuid}/`)

  await page.goto(`/app/articles/${radio}`)
  const card = page.locator('[data-slot=collapsible]').filter({ has: page.getByText(t('history.title'), { exact: true }) })
  await card.locator('[data-slot=collapsible-trigger]').click()
  const rows = card.getByRole('listitem')
  await expect(rows).toHaveCount(6)
  for (const [index, texts] of [
    [t('history.pieceDeleted', { piece: 'SN-2' })],
    [t('history.pieceBack', { piece: 'SN-2' })],
    [t('history.pieceGone', { piece: 'SN-2' })],
    [t('history.pieceSerialNumber', { before: 'SN-1', after: 'SN-2' }), t('history.pieceNote', { piece: 'SN-2', before: '–', after: 'scratched' })],
    [t('history.pieceRecorded', { piece: 'SN-1' }), t('history.pieceRecorded', { piece: 'blue sticker' })],
  ].entries()) {
    for (const line of texts) await expect(rows.nth(index)).toContainText(line)
  }
  await rows.first().scrollIntoViewIfNeeded()
  await look(page, 'history-pieces')
  await expectFitsOnBoth(page)
})
