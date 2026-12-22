import { useEffect, useState } from "react"

import { collectionsApi, type BusyPeriod, type PublicOffer } from "./api"

// How many entries and kits the backend takes in one request, see loan_requests.py.
export const MAX_ITEMS = 20

/** The first and last day, or "" while they aren't chosen. */
export type Days = { startsOn: string; endsOn: string }

/** An entry or kit a visitor asks for. Its own days only count without samePeriod. */
export type DraftLine = Days & { entry: PublicOffer; quantity: string }

/** A request that a visitor puts together. The page keeps it while more entries are chosen, and nothing stores it. */
export type RequestDraft = Days & {
  lines: DraftLine[]
  samePeriod: boolean
  needsEverything: boolean
  name: string
  email: string
  contact: string
  message: string
}

const NO_DAYS: Days = { startsOn: "", endsOn: "" }

export const EMPTY_DRAFT: RequestDraft = {
  ...NO_DAYS, lines: [], samePeriod: true, needsEverything: false, name: "", email: "", contact: "", message: "",
}

export const withEntry = (draft: RequestDraft, entry: PublicOffer): RequestDraft =>
  ({ ...draft, lines: [...draft.lines, { ...NO_DAYS, entry, quantity: "1" }] })

export function withoutEntry(draft: RequestDraft, id: string): RequestDraft {
  const lines = draft.lines.filter((line) => line.entry.id !== id)
  // The days of the only one left become the common ones, see hasOwnPeriods().
  const days = hasOwnPeriods(draft) && lines.length === 1 ? { startsOn: lines[0].startsOn, endsOn: lines[0].endsOn } : {}
  return { ...draft, ...days, lines }
}

/** Whether each entry has its own days. With a single entry there is no difference. */
export const hasOwnPeriods = (draft: RequestDraft) => !draft.samePeriod && draft.lines.length > 1

export function overlaps(periods: BusyPeriod[] | undefined, { startsOn, endsOn }: Days) {
  return Boolean(startsOn && endsOn && periods?.some((period) => period.starts_on <= endsOn && period.ends_on >= startsOn))
}

/** The days on which nothing is free, by the id of the entry or kit. They are missing while they load or if that failed. */
export function useBusyPeriods(token: string, entries: PublicOffer[]) {
  const [periods, setPeriods] = useState<Record<string, BusyPeriod[]>>({})
  // A text, so the effect only runs when other entries are chosen.
  const missing = entries.filter(({ id }) => !(id in periods)).map(({ id, items }) => `${items ? "kits" : "entries"}/${id}`).join(" ")

  useEffect(() => {
    let active = true
    for (const [kind, id] of missing.split(" ").filter(Boolean).map((path) => path.split("/"))) {
      // Without the calendar the form still works: sending checks the days as well.
      collectionsApi.busyPeriods(token, kind as "entries" | "kits", id).then((loaded) => {
        if (active) setPeriods((current) => ({ ...current, [id]: loaded }))
      }).catch(() => undefined)
    }
    return () => { active = false }
  }, [token, missing])

  return periods
}
