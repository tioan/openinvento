import { useMemo, useState, useSyncExternalStore } from "react"

import { ApiError } from "@/utils/api/base"
import { labelBatchesApi, type SheetFormats, type SheetOptions } from "@/utils/api/label-batches"
import { OWN_FORMAT, readSheetOptions, type SheetField, type SheetProblem } from "@/utils/sheet-options"
import { getSheetSettings, NO_SHIFT, saveSheetSettings, SHEET_MEASURES, subscribeToSheetSettings, type OwnSheet, type SheetShift } from "@/utils/sheet-settings"
import { useLoaded } from "@/hooks/use-loaded"

// The formats only change with the server, so several forms on a page share them.
let request: Promise<SheetFormats> | null = null
const loadFormats = () => {
  request ??= labelBatchesApi.formats().catch((reason: unknown) => {
    request = null
    throw reason
  })
  return request
}

const NOTHING_YET: SheetFormats = { formats: [], own: {}, max_shift: 0 }
const FIELDS: SheetField[] = ["format", "start", "shift_right", "shift_down", ...SHEET_MEASURES]

/** The field that the server refused, e.g. "own.columns". */
function refusedField(reason: unknown): { field: SheetField; problem: SheetProblem } | null {
  const payload = reason instanceof ApiError ? reason.payload as { code?: string; params?: Record<string, unknown> } | null : null
  if (payload?.code !== "invalid_parameter") return null
  const { parameter, minimum: min, maximum: max } = payload.params ?? {}
  const name = String(parameter).split(".").at(-1)
  const field = FIELDS.find((known) => known === name)
  if (!field) return null
  return { field, problem: typeof min === "number" && typeof max === "number" ? { code: "range", min, max } : { code: "refused" } }
}

/**
 * The paper that labels are printed on. The format, the correction and an own format are remembered in the browser.
 * The start position isn't: the next sheet has other free labels.
 */
export function useSheetChoice() {
  const { data, error: loadError } = useLoaded(loadFormats)
  const settings = useSyncExternalStore(subscribeToSheetSettings, getSheetSettings)
  // Another form on the page can choose another format.
  const [chosen, setChosen] = useState(settings.format)
  const [start, setStartText] = useState("1")
  // Fields that are still empty are only marked once somebody wants to print.
  const [checked, setChecked] = useState(false)
  const [refused, setRefused] = useState<ReturnType<typeof refusedField>>(null)
  const [attempts, setAttempts] = useState(0)

  const formats = data ?? NOTHING_YET
  const format = chosen === OWN_FORMAT ? null : formats.formats.find(({ id }) => id === chosen) ?? formats.formats[0] ?? null
  const id = format?.id ?? OWN_FORMAT
  const { options, perPage, problems } = useMemo(
    () => readSheetOptions({ formats, format, settings, start }),
    [formats, format, settings, start],
  )
  const shift = settings.shifts[id] ?? NO_SHIFT

  function setFormat(next: string) {
    setChosen(next)
    setStartText("1")
    setChecked(false)
    setRefused(null)
    saveSheetSettings({ format: next })
  }

  function setStart(next: string) {
    setStartText(next)
    setRefused(null)
  }

  function setShift(changes: Partial<SheetShift>) {
    setRefused(null)
    saveSheetSettings({ shifts: { ...getSheetSettings().shifts, [id]: { ...shift, ...changes } } })
  }

  function setOwn(changes: Partial<OwnSheet>) {
    setRefused(null)
    saveSheetSettings({ own: { ...getSheetSettings().own, ...changes } })
  }

  function problemOf(field: SheetField): SheetProblem | null {
    if (refused?.field === field) return refused.problem
    const problem = problems[field] ?? null
    const empty = field in settings.own && !settings.own[field as keyof OwnSheet].trim()
    return problem && (checked || !empty) ? problem : null
  }

  const valid = data !== null && Object.keys(problems).length === 0

  return {
    loadError,
    formats: data,
    format,
    id,
    /** Labels on one page, null while an own format isn't complete. */
    perPage,
    start,
    /** The start position as a number, 1 while the field has none. */
    startNumber: problems.start ? 1 : options.start,
    shift,
    own: settings.own,
    setFormat,
    setStart,
    setShift,
    setOwn,
    problemOf,
    /** How often printing stopped at a field, so that the form can show it. */
    attempts,
    valid,
    /** What to send. Only use it while valid, or take the answer of check(). */
    options,
    /** The options, or null after marking what is missing or wrong. */
    check(): SheetOptions | null {
      setChecked(true)
      setRefused(null)
      if (valid) return options
      setAttempts((current) => current + 1)
      return null
    },
    /** Marks the field the server refused. Returns false if the error is about something else. */
    refuse(reason: unknown) {
      const field = refusedField(reason)
      setRefused(field)
      if (field) setAttempts((current) => current + 1)
      return field !== null
    },
  }
}

export type SheetChoice = ReturnType<typeof useSheetChoice>
