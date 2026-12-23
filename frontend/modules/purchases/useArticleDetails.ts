import { useEffect, useEffectEvent, useState } from "react"

import { purchasesApi, type EntryPurchases } from "./api"

/** What the form needs to know about an article that was chosen: its pieces and its own fields. */
export function useArticleDetails(entry: string, onLoaded?: (details: EntryPurchases) => void) {
  const [loaded, setLoaded] = useState<{ entry: string; details: EntryPurchases | null } | null>(null)
  const handleLoaded = useEffectEvent((details: EntryPurchases) => onLoaded?.(details))

  useEffect(() => {
    if (!entry) return
    let active = true
    purchasesApi.entry(entry).then((details) => {
      if (!active) return
      setLoaded({ entry, details })
      handleLoaded(details)
    }).catch(() => {
      if (active) setLoaded({ entry, details: null })
    })
    return () => { active = false }
  }, [entry])

  const current = loaded?.entry === entry ? loaded : null
  return { details: current?.details ?? null, failed: current !== null && current.details === null }
}
