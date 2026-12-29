import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

/** Loads something once for a dialog. `load` has to be the same function each time. */
export function useLoaded<T>(load: () => Promise<T>) {
  const { t } = useTranslation()
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState("")
  useEffect(() => {
    let active = true
    load().then(
      (loaded) => { if (active) setData(loaded) },
      (reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : t("bulk.failed")) },
    )
    return () => { active = false }
  }, [load, t])
  return { data, error }
}
