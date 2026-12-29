import { useCallback, useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import { ApiError } from "@/utils/api/base"

import { collectionErrorMessage, collectionsApi, type CollectionDetail } from "./api"

export type RunCollectionAction = (action: () => Promise<CollectionDetail | void>, fallbackKey: string) => Promise<boolean>

/** One collection for a page about it: loaded, changed by the actions of the page, loaded again on request. */
export function useCollection(uuid: string) {
  const { t } = useTranslation()
  const [collection, setCollection] = useState<CollectionDetail | null>(null)
  const [notFound, setNotFound] = useState(false)
  // Translated when shown, so a language change doesn't load the collection again.
  const [loadError, setLoadError] = useState<unknown>(null)
  const [attempt, setAttempt] = useState(0)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const changes = useRef(0)

  useEffect(() => {
    let active = true
    collectionsApi.get(uuid).then((loaded) => {
      if (active) setCollection(loaded)
    }).catch((err: unknown) => {
      if (!active) return
      if (err instanceof ApiError && err.status === 404) setNotFound(true)
      else setLoadError(err)
    })
    return () => { active = false }
  }, [uuid, attempt])

  const run: RunCollectionAction = useCallback(async (action, fallbackKey) => {
    changes.current += 1
    setBusy(true)
    setError("")
    try {
      const updated = await action()
      if (updated) setCollection(updated)
      return true
    } catch (err) {
      setError(collectionErrorMessage(err, t, fallbackKey))
      return false
    } finally {
      setBusy(false)
    }
  }, [t])

  /** Takes the result of a change that reported its own errors, as a dialog does. */
  const show = useCallback((updated: CollectionDetail) => {
    changes.current += 1
    setCollection(updated)
  }, [])

  const reload = useCallback(() => setAttempt((count) => count + 1), [])

  /** After a failed first load. */
  const retry = useCallback(() => {
    setLoadError(null)
    setAttempt((count) => count + 1)
  }, [])

  /** Loads the collection again after a decision on a request, unless a newer change brings its own result. */
  async function refresh() {
    const before = changes.current
    try {
      const loaded = await collectionsApi.get(uuid)
      if (changes.current === before) setCollection(loaded)
    } catch {
      // The page still shows the state before; only the number of open requests is old.
    }
  }

  return { collection, notFound, loadError, error, busy, run, show, reload, retry, refresh }
}
