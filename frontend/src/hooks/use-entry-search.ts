import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import { inventoryApi, type SearchPageResult } from "@/utils/api/inventory"

// How many entries are added at once.
const STEP = 24

// The most the server gives at once.
const MAX_STEP = 100

const load = (request: string, offset: number, limit = STEP) => {
  const params = new URLSearchParams(request)
  params.set("limit", String(limit))
  params.set("offset", String(offset))
  return inventoryApi.search(params)
}

/** The first results of a search, at least as many as wanted if there are that many. */
async function loadFirst(request: string, wanted: number) {
  const page = await load(request, 0, Math.min(wanted, MAX_STEP))
  const results = new Map(page.results.map((entry) => [entry.uuid, entry]))
  let count = page.count
  for (let offset = MAX_STEP; offset < Math.min(wanted, count); offset += MAX_STEP) {
    const next = await load(request, offset, MAX_STEP)
    count = next.count
    for (const entry of next.results) results.set(entry.uuid, entry)
  }
  return { ...page, count, results: [...results.values()] }
}

/**
 * Searches entries and loads the results in steps. request has the parameters of the search API without limit and
 * offset, or is null as long as there is nothing to search. While a new request runs, found is still the old one.
 * After entries were changed in the list, as many as before are loaded again.
 */
export function useEntrySearch(request: string | null) {
  const { t } = useTranslation()
  const [found, setFound] = useState<(SearchPageResult & { request: string }) | null>(null)
  const [failed, setFailed] = useState<{ request: string; message: string } | null>(null)
  const loadingMore = useRef<string | null>(null)

  useEffect(() => {
    if (request === null) return
    let active = true
    load(request, 0).then(
      (page) => { if (active) { setFound({ ...page, request }); setFailed(null) } },
      (reason: unknown) => { if (active) setFailed({ request, message: reason instanceof Error ? reason.message : t("search.errors.search") }) },
    )
    return () => { active = false }
  }, [request, t])

  const loaded = found?.results.length ?? 0
  useEffect(() => {
    if (request === null) return
    let active = true
    const reload = () => {
      loadFirst(request, Math.max(loaded, STEP)).then(
        (page) => { if (active) setFound({ ...page, request }) },
        (reason: unknown) => { if (active) setFailed({ request, message: reason instanceof Error ? reason.message : t("search.errors.search") }) },
      )
    }
    window.addEventListener("openinvento:inventory-moved", reload)
    return () => { active = false; window.removeEventListener("openinvento:inventory-moved", reload) }
  }, [request, loaded, t])

  /** Loads all results, up to a number. */
  async function loadAll(max: number) {
    if (request === null) return []
    const page = await loadFirst(request, max)
    setFound((current) => current?.request === request ? { ...page, request } : current)
    return page.results
  }

  function loadMore() {
    if (!found || found.request !== request) return
    const offset = found.results.length
    const step = `${request} ${offset}`
    if (loadingMore.current === step) return
    loadingMore.current = step
    load(found.request, offset).then(
      (page) => setFound((current) => {
        if (current?.request !== found.request || current.results.length !== offset) return current
        // An entry that was added or renamed meanwhile can move one that is already here to the next step.
        const known = new Set(current.results.map((entry) => entry.uuid))
        const results = [...current.results, ...page.results.filter((entry) => !known.has(entry.uuid))]
        // Without anything new, the end is reached, whatever the count says.
        return { ...current, count: results.length === offset ? offset : page.count, results }
      }),
      (reason: unknown) => setFailed({ request: found.request, message: reason instanceof Error ? reason.message : t("search.errors.search") }),
    ).finally(() => { loadingMore.current = null })
  }

  const error = failed !== null && failed.request === request ? failed.message : ""
  return { found, error, loading: request !== null && !error && found?.request !== request, loadMore, loadAll }
}
