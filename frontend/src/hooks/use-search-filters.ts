import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { inventoryApi, type SearchFilters } from "@/utils/api/inventory"

/** The areas, fields and filters of modules of an inventory ("all" for all), or null while they load. */
export function useSearchFilters(inventory: string | null) {
  const { t } = useTranslation()
  const [loaded, setLoaded] = useState<{ inventory: string; filters: SearchFilters | null; error: string } | null>(null)
  useEffect(() => {
    if (inventory === null) return
    let active = true
    inventoryApi.searchFilters(inventory).then(
      (filters) => { if (active) setLoaded({ inventory, filters, error: "" }) },
      (reason: unknown) => { if (active) setLoaded({ inventory, filters: null, error: reason instanceof Error ? reason.message : t("search.errors.search") }) },
    )
    return () => { active = false }
  }, [inventory, t])
  return loaded?.inventory === inventory ? loaded : { filters: null, error: "" }
}
