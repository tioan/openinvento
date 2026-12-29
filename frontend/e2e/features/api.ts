import { expect, type Page } from '@playwright/test'

/** Call the API with the session of the page. */
export async function call(page: Page, method: string, url: string, data?: object) {
  const token = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value ?? ''
  const response = await page.request.fetch(url, { method, data, headers: { 'X-CSRFToken': token, Referer: page.url() } })
  expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBe(true)
  return response.status() === 204 ? null : response.json()
}

const list = async (page: Page, url: string) => {
  const answer = await call(page, 'GET', url)
  return answer.results ?? answer
}

export const selectedInventory = async (page: Page): Promise<{ uuid: string; name: string }> => {
  const uuid = await page.evaluate(() => Object.values(localStorage).find((value) => /^[0-9a-f-]{36}$/.test(value)))
  const inventories = await list(page, '/api/inventories/')
  return inventories.find((inventory: { uuid: string }) => inventory.uuid === uuid) ?? inventories[0]
}

type NewEntry = { type?: string; category?: string; tags?: string[]; manufacturer?: string; [key: string]: unknown }

/** Creates things in one inventory and deletes them again. */
export class Fixtures {
  private urls: string[] = []
  private page: Page
  readonly inventory: string

  constructor(page: Page, inventory: string) {
    this.page = page
    this.inventory = inventory
  }

  async create(kind: string, data: object): Promise<string> {
    const made = await call(this.page, 'POST', `/api/${kind}/`, { inventory: this.inventory, ...data })
    this.urls.push(`/api/${kind}/${made.uuid}/`)
    return made.uuid
  }

  async entry(name: string, { type = 'article', manufacturer, ...data }: NewEntry = {}) {
    const values: { field: string; value: unknown }[] = []
    if (manufacturer !== undefined) values.push({ field: await this.field('manufacturer'), value: manufacturer })
    return this.create('entries', { name, type, ...data, ...(values.length > 0 ? { field_values_input: values } : {}) })
  }

  /** The uuid of a field that all categories have. */
  async field(key: string): Promise<string> {
    const fields = await list(this.page, `/api/category-fields/?inventory=${this.inventory}`)
    return fields.find((field: { key: string; category: string | null }) => field.key === key && !field.category).uuid
  }

  /** Deletes everything it made, without what the test has deleted already. */
  async remove(gone: string[] = []) {
    for (const url of this.urls.splice(0).reverse()) {
      if (gone.some((uuid) => url.includes(uuid))) continue
      // Confirms that something may still be lent out or reserved. Older versions don't ask.
      await call(this.page, 'DELETE', url.startsWith('/api/entries/') ? `${url}?include_busy=true` : url)
    }
  }
}

/** Write what visitors and members should know about borrowing an entry. A note that is left out stays. */
export const setLendingNotes = (page: Page, entry: string, notes: { public_note?: string; internal_note?: string }) =>
  call(page, 'PUT', `/api/loans/entries/${entry}/notes/`, notes)

/** Make the sales page of an inventory public and return its address, or make it private again. */
export async function publishSales(page: Page, inventory: string, visible = true): Promise<string> {
  const settings = await call(page, visible ? 'PUT' : 'DELETE', `/api/sales/inventories/${inventory}/public/`)
  return visible ? new URL(`/public/sales/${settings.public_token}`, page.url()).href : ''
}
