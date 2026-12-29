import { useCallback, useEffect, useRef, useState } from "react"

import { stocktakeApi, type Line, type Stocktake } from "./api"
import { mergeLines, replaceLines } from "./lines"

const RELOAD_MS = 10_000

/** A stocktake with its lines. While it is running and the page is visible, the changes of others are loaded too. */
export function useStocktake(uuid: string) {
  const [data, setData] = useState<{ stocktake: Stocktake; lines: Line[]; recordsLosses: boolean } | null>(null)
  const [error, setError] = useState<unknown>(null)
  const asOf = useRef<string | null>(null)
  // Goes up with each request and each change of one's own. An answer from before that would take the change back.
  const version = useRef(0)

  const load = useCallback(async (all = false) => {
    const own = ++version.current
    try {
      const answer = await stocktakeApi.lines(uuid, all ? null : asOf.current)
      if (own !== version.current) return
      asOf.current = answer.as_of
      setData((current) => ({
        stocktake: answer.stocktake, lines: mergeLines(current?.lines ?? [], answer), recordsLosses: answer.records_losses,
      }))
      setError(null)
    } catch (reason) {
      if (own === version.current) setError(reason)
    }
  }, [uuid])

  /** Shows changed lines at once. The next answer of the server has them too. */
  const apply = useCallback((changed: Line[], removed?: string) => {
    version.current++
    setData((current) => current && { ...current, lines: replaceLines(current.lines, changed, removed) })
  }, [])

  const setStocktake = useCallback((stocktake: Stocktake) => setData((current) => current && { ...current, stocktake }), [])

  const finished = Boolean(data?.stocktake.finished_at)
  useEffect(() => { void load(true) }, [load])
  useEffect(() => {
    if (finished) return
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void load() }, RELOAD_MS)
    const comeBack = () => { if (document.visibilityState === "visible") void load(true) }
    document.addEventListener("visibilitychange", comeBack)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", comeBack)
    }
  }, [finished, load])

  return { data, error, load, apply, setStocktake }
}
