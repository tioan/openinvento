import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import { inventoryApi, type SearchPageResult } from "@/utils/api/inventory"

// How many entries are added at once.
const STEP = 24

const load = (request: string, offset: number) => {
  const params = new URLSearchParams(request)
  params.set("limit", String(STEP))
  params.set("offset", String(offset))
  return inventoryApi.search(params)
}

/**
 * Searches entries and loads the results in steps. request has the parameters of the search API without limit and
 * offset, or is null as long as there is nothing to search. While a new request runs, found is still the old one.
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
  return { found, error, loading: request !== null && !error && found?.request !== request, loadMore }
}
