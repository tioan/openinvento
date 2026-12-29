import { useEffect, useMemo, useState } from "react"

import { getCategoryLabel } from "@/utils/i18n-labels"

import { purchasesApi, type EntryOption } from "./api"
import { placeOptions } from "./drafts"
import type { Option } from "./EntryPicker"

export type FormChoices = { articles: Option[]; places: Option[]; categories: Option[]; shops: string[] }

type Loaded = { entries: EntryOption[]; categories: { uuid: string; name: string }[]; shops: string[] }

/** Everything the form offers to choose from, or null while it loads. Failing leaves the lists empty. */
export function useFormChoices(inventory: string): { choices: FormChoices | null; error: unknown } {
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    let active = true
    Promise.all([purchasesApi.entries(inventory), purchasesApi.categories(inventory), purchasesApi.list(inventory)])
      .then(([entries, categories, { shops }]) => {
        if (active) setLoaded({ entries, categories, shops })
      })
      .catch((err: unknown) => {
        if (active) setError(err)
      })
    return () => { active = false }
  }, [inventory])

  const choices = useMemo(() => loaded && {
    articles: loaded.entries.filter(({ type }) => type === "article").map(({ uuid, name }) => ({ uuid, label: name })),
    places: placeOptions(loaded.entries),
    categories: loaded.categories.map(({ uuid, name }) => ({ uuid, label: getCategoryLabel(name) })),
    shops: loaded.shops,
  }, [loaded])
  return { choices, error }
}
