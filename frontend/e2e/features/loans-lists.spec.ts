import { expect, test, type Page } from '@playwright/test'
import { day, has, hasText, t } from '../support.ts'
import { call, Fixtures, selectedInventory } from './api.ts'
import { expectFitsOnPhone, loanList, look, showLoans, type LoanList } from './helpers.ts'

test.skip(!has('modules/loans/LoansPage.tsx'), 'no loans module')
test.skip(!hasText('loans.lists.label'), 'the loans page shows all its lists at once')

type Checklist = { id: number; kind: string; inventory: string | null }

const pressed = (page: Page, list: LoanList) => expect(loanList(page, list)).toHaveAttribute('aria-pressed', 'true')
const openRows = (page: Page, list: LoanList) => loanList(page, list).locator('span.tabular-nums')

test('the loans page shows one list at a time, with the number of open rows', async ({ page }) => {
  test.skip(!has('modules/loans/ReservationList.tsx'), 'no reservations')
  await page.goto('/app/areas')
  const made = new Fixtures(page, (await selectedInventory(page)).uuid)
  const lamp = await made.entry('Lists lamp', { quantity: 3 })
  try {
    await page.goto('/app/loans')
    await pressed(page, 'loans')
    // Other tests may have left reservations.
    const before = await loanList(page, 'reservations').count() === 0 ? 0 : Number(await openRows(page, 'reservations').innerText())
    await call(page, 'POST', '/api/loans/reservations/', { entry: lamp, quantity: 1, starts_on: day(5), ends_on: day(6), notes: '' })
    await page.reload()
    await pressed(page, 'loans')
    await expect(openRows(page, 'reservations')).toHaveText(String(before + 1))
    await look(page, 'loans-list')

    await showLoans(page, 'reservations')
    await expect(page).toHaveURL(/\/app\/loans\?view=reservations$/)
    await pressed(page, 'reservations')
    // The pressed button says which list this is: its heading is only read out.
    const heading = page.getByRole('heading', { name: t('loans.reservations.title'), exact: true, level: 2 })
    await expect(heading).toHaveCount(1)
    await expect(heading).toHaveClass(/sr-only/)
    await expect(page.getByRole('main').getByText('Lists lamp')).toBeVisible()
    await expect(page.getByRole('heading', { name: t('loans.history'), exact: true })).toHaveCount(0)
    await expectFitsOnPhone(page)
    await look(page, 'loans-reservations')

    await page.reload()
    await pressed(page, 'reservations')
    await showLoans(page, 'loans')
    await expect(page).toHaveURL(/\/app\/loans$/)
    await pressed(page, 'loans')
    // Choosing added no steps: the way back leads to the page before the loans.
    await page.goBack()
    await expect(page).toHaveURL(/\/app\/areas$/)
  } finally {
    await made.remove()
  }
})

test('a list that is not offered opens the loans', async ({ page }) => {
  await page.goto('/app/loans?view=nothing')
  await pressed(page, 'loans')
  // The administrator lends without asking, so there are no requests of their own, and no button for them.
  await expect(loanList(page, 'own-requests')).toHaveCount(0)
  await page.goto('/app/loans?view=own-requests')
  await pressed(page, 'loans')
})

test('the calendar keeps its view and its day in the address', async ({ page }) => {
  test.skip(!has('modules/loans/CalendarPage.tsx'), 'no calendar')
  const view = (name: 'month' | 'week') => page.getByRole('group', { name: t('loans.calendar.view'), exact: true }).locator(`[data-value=${name}]`)
  // The buttons of the views have a value, the days have none.
  const chosenDay = page.locator('main button[aria-pressed=true]:not([data-value])')
  // The name of a day ends with the number of its entries, which come a moment later.
  const date = async () => (await chosenDay.getAttribute('aria-label') ?? '').replace(/,[^,]*$/, '')
  const named = (name: string) => new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')},`)
  await page.goto('/app/areas')
  await page.goto('/app/loans/calendar')
  await expect(view('month')).toHaveAttribute('aria-pressed', 'true')
  await expect(chosenDay).toHaveCount(1)
  const today = await date()
  await look(page, 'loans-calendar-month')

  await view('week').click()
  await expect(page).toHaveURL(/\/app\/loans\/calendar\?view=week$/)
  await page.getByRole('button', { name: t('loans.calendar.next.week'), exact: true }).click()
  await expect(page).toHaveURL(/\/app\/loans\/calendar\?view=week&day=\d{4}-\d{2}-\d{2}$/)
  const address = page.url()
  // The address changes a moment before the page shows the other day.
  await expect(chosenDay).not.toHaveAttribute('aria-label', named(today))
  const name = await date()
  await expectFitsOnPhone(page)
  await look(page, 'loans-calendar-week')

  await page.reload()
  await expect(page).toHaveURL(address)
  await expect(view('week')).toHaveAttribute('aria-pressed', 'true')
  await expect(chosenDay).toHaveAttribute('aria-label', named(name))

  // Today needs no name in the address, and neither does the month.
  await page.getByRole('button', { name: t('loans.calendar.today'), exact: true }).click()
  await expect(page).toHaveURL(/\/app\/loans\/calendar\?view=week$/)
  await view('month').click()
  await expect(page).toHaveURL(/\/app\/loans\/calendar$/)
  await page.goBack()
  await expect(page).toHaveURL(/\/app\/areas$/)

  // A day that does not exist is today.
  await page.goto('/app/loans/calendar?view=year&day=2026-02-31')
  await expect(view('month')).toHaveAttribute('aria-pressed', 'true')
  await expect(chosenDay).toHaveCount(1)
})

test('a second list for the whole inventory can not be chosen', async ({ page }) => {
  test.skip(!has('modules/loans/ChecklistsPage.tsx'), 'no checklists')
  await page.goto('/app/areas')
  const inventory = (await selectedInventory(page)).uuid
  const settings = `/api/loans/settings/${inventory}/`
  const before = await call(page, 'GET', settings)
  await call(page, 'PATCH', settings, { lending_checklists: true })
  const lists: Checklist[] = await call(page, 'GET', `/api/loans/checklists/?inventory=${inventory}`)
  const made: Checklist | undefined = lists.some((list) => list.kind === 'lend' && list.inventory !== null) ? undefined
    : await call(page, 'POST', '/api/loans/checklists/', { kind: 'lend', inventory, add_general: false, items: [{ text: 'Everything is there', required: false, blocks_lending: false }] })
  try {
    await page.goto('/app/loans/checklists')
    const section = page.locator('main section section').filter({ hasText: t('loans.checklists.kinds.lend.title') })
    await section.getByRole('button', { name: t('loans.checklists.new'), exact: true }).click()
    const place = (name: string) => section.getByRole('group', { name: t('loans.checklists.place.label'), exact: true }).locator(`[data-value=${name}]`)
    await expect(place('inventory')).toBeDisabled()
    await expect(place('category')).toHaveAttribute('aria-pressed', 'true')
    await place('entry').click()
    await expect(place('entry')).toHaveAttribute('aria-pressed', 'true')
    await expectFitsOnPhone(page)
    await look(page, 'loans-checklist-form')
  } finally {
    if (made) await call(page, 'DELETE', `/api/loans/checklists/${made.id}/`)
    await call(page, 'PATCH', settings, { lending_checklists: before.lending_checklists })
  }
})
