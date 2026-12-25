import { useEffect, useState } from "react"

/** Loads a report, and loads it again after entries were changed in the list. `load` has to stay the same function. */
export function useReport<T>(load: () => Promise<T[]>) {
  const [loaded, setLoaded] = useState<{ load: () => Promise<T[]>; rows: T[] | null } | null>(null)
  useEffect(() => {
    let active = true
    const reload = () => {
      load().then(
        (rows) => { if (active) setLoaded({ load, rows }) },
        () => { if (active) setLoaded({ load, rows: null }) },
      )
    }
    reload()
    window.addEventListener("openinvento:inventory-moved", reload)
    return () => { active = false; window.removeEventListener("openinvento:inventory-moved", reload) }
  }, [load])
  const current = loaded?.load === load ? loaded : null
  return { rows: current?.rows ?? null, failed: current !== null && current.rows === null }
}
