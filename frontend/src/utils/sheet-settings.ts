import type { SheetMeasures } from "@/utils/api/label-batches"

// What belongs to the printer and the paper on this device, remembered per browser. Everything is kept as typed.
export type SheetShift = { right: string; down: string }
export type OwnSheet = Record<keyof SheetMeasures, string>
export type SheetSettings = {
  // The format that was chosen last, "" for none yet.
  format: string
  // The correction for each format, because each kind of paper runs through the printer differently.
  shifts: Record<string, SheetShift>
  own: OwnSheet
}

const STORAGE_KEY = "openinvento:label-sheets"

export const NO_SHIFT: SheetShift = { right: "0", down: "0" }

// An own format starts with A4 and no labels yet.
const EMPTY_OWN: OwnSheet = {
  page_width: "210", page_height: "297", columns: "", rows: "", label_width: "", label_height: "",
  left: "", top: "", pitch_x: "", pitch_y: "",
}

export const SHEET_MEASURES = Object.keys(EMPTY_OWN) as (keyof SheetMeasures)[]

const asObject = (value: unknown) => (value && typeof value === "object" ? value : {}) as Record<string, unknown>
const asText = (value: unknown, fallback: string) => typeof value === "string" ? value : fallback

function read(): SheetSettings {
  let stored: Record<string, unknown> = {}
  try {
    stored = asObject(JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? "{}"))
  } catch {
    // Storage blocked or invalid JSON.
  }
  const own = asObject(stored.own)
  return {
    format: asText(stored.format, ""),
    shifts: Object.fromEntries(Object.entries(asObject(stored.shifts)).map(([format, value]) => {
      const shift = asObject(value)
      return [format, { right: asText(shift.right, "0"), down: asText(shift.down, "0") }]
    })),
    own: Object.fromEntries(SHEET_MEASURES.map((key) => [key, asText(own[key], EMPTY_OWN[key])])) as OwnSheet,
  }
}

let settings: SheetSettings | null = null
const listeners = new Set<() => void>()

export function getSheetSettings(): SheetSettings {
  settings ??= read()
  return settings
}

export function saveSheetSettings(changes: Partial<SheetSettings>) {
  settings = { ...getSheetSettings(), ...changes }
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings))
  } catch {
    // Storage can be blocked, e.g. in a private window. The settings then last until the page is loaded again.
  }
  listeners.forEach((listener) => listener())
}

export function subscribeToSheetSettings(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
