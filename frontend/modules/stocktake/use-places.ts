import { useEffect, useState } from "react"

import { joinPath, stocktakeApi, type Place } from "./api"

export const labelOf = (place: Place) => joinPath([...place.path, place.name])

/** All areas, shelves and boxes of an inventory, sorted by what they are in. */
export function usePlaces(inventory: string) {
  const [places, setPlaces] = useState<Place[]>([])
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    let active = true
    stocktakeApi.places(inventory).then((loaded) => {
      if (active) setPlaces(loaded.sort((a, b) => labelOf(a).localeCompare(labelOf(b), undefined, { numeric: true })))
    }).catch((reason: unknown) => { if (active) setError(reason) })
    return () => { active = false }
  }, [inventory])
  return { places, error }
}
