import { useCallback, useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { salesErrorMessage } from "./api"

/** What a page of the module shows. It is loaded again after each action, also after a failed one. */
export function useSalesData<T>(load: () => Promise<T>) {
  const { t } = useTranslation()
  const [loaded, setLoaded] = useState<T | null>(null)
  // Translated when shown, so a language change doesn't load the lists again.
  const [loadError, setLoadError] = useState<unknown>(null)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let active = true
    load().then((next) => {
      if (active) setLoaded(next)
    }).catch((err: unknown) => {
      if (active) setLoadError(err)
    })
    return () => { active = false }
  }, [load])

  const run = useCallback(async (action: () => Promise<unknown>, fallbackKey: string) => {
    setBusy(true)
    setError("")
    try {
      await action()
    } catch (err) {
      setError(salesErrorMessage(err, t, fallbackKey))
    }
    // Also after an error: someone else may have changed it.
    try {
      setLoaded(await load())
    } catch (err) {
      setError((previous) => previous || salesErrorMessage(err, t, "sales.errors.load"))
    }
    setBusy(false)
  }, [load, t])

  return { loaded, loadError, error, busy, run }
}
