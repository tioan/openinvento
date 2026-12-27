import { MAX_BATCH, type SheetFormat, type SheetFormats, type SheetMeasures, type SheetOptions } from "@/utils/api/label-batches"

import { NO_SHIFT, SHEET_MEASURES, type SheetSettings } from "./sheet-settings"

export const OWN_FORMAT = "own"

export type SheetField = "format" | "start" | "shift_right" | "shift_down" | keyof SheetMeasures
/** What is wrong with a field: a key below labelBatches.sheet.errors with its values. */
export type SheetProblem = { code: string; min?: number; max?: number }
export type SheetProblems = Partial<Record<SheetField, SheetProblem>>

/** A typed number. NaN if it is none. A comma counts as a decimal point. */
export const toNumber = (text: string) => text.trim() === "" ? NaN : Number(text.trim().replace(",", "."))

const isWhole = (field: keyof SheetMeasures) => field === "columns" || field === "rows"
// The distances can stay empty for labels without a gap between them.
const pitches = { pitch_x: "label_width", pitch_y: "label_height" } as const
// As on the server: makers round their measures.
const TOLERANCE = 0.05

function numberProblem(text: string, { whole = false, min, max }: { whole?: boolean; min: number; max?: number }): SheetProblem | null {
  const value = toNumber(text)
  if (Number.isNaN(value)) return { code: "number" }
  if (whole && !Number.isInteger(value)) return { code: "whole" }
  if (value < min || (max !== undefined && value > max)) return max === undefined ? { code: "min", min } : { code: "range", min, max }
  return null
}

/** The measures of an own format, and what is wrong with them. */
export function readOwnSheet(typed: SheetSettings["own"], limits: SheetFormats["own"]) {
  const texts = { ...typed }
  for (const [pitch, size] of Object.entries(pitches) as [keyof typeof pitches, keyof SheetMeasures][]) {
    if (!texts[pitch].trim()) texts[pitch] = texts[size]
  }
  const problems: SheetProblems = {}
  for (const field of SHEET_MEASURES) {
    // An empty size is only reported once, not for the distance that follows from it.
    if (field in pitches && !typed[field].trim()) continue
    const smallest = isWhole(field) ? 1 : 0
    const problem = numberProblem(texts[field], { whole: isWhole(field), min: limits[field]?.min ?? smallest, max: limits[field]?.max })
    if (problem) problems[field] = problem
  }
  const measures = Object.fromEntries(SHEET_MEASURES.map((field) => [field, toNumber(texts[field])])) as SheetMeasures
  const { page_width, page_height, columns, rows, label_width, label_height, left, top, pitch_x, pitch_y } = measures
  if (Object.keys(problems).length === 0) {
    // As many labels on a page as there may be rows.
    if (limits.rows && columns * rows > limits.rows.max) problems.rows = { code: "range", min: 1, max: Math.floor(limits.rows.max / columns) }
    if (columns > 1 && pitch_x < label_width - TOLERANCE) problems.pitch_x = { code: "overlap" }
    if (rows > 1 && pitch_y < label_height - TOLERANCE) problems.pitch_y = { code: "overlap" }
    if (left + (columns - 1) * pitch_x + label_width > page_width + TOLERANCE) problems.columns = { code: "tooWide" }
    if (top + (rows - 1) * pitch_y + label_height > page_height + TOLERANCE) problems.rows = { code: "tooHigh" }
  }
  return { measures, problems }
}

/** Labels on one page. null while the measures of an own format are missing. */
export function labelsPerPage(measures: Pick<SheetMeasures, "columns" | "rows"> | null) {
  if (!measures || ![measures.columns, measures.rows].every((count) => Number.isInteger(count) && count > 0)) return null
  return measures.columns * measures.rows
}

/** What is sent for the chosen format, and what is wrong with it. */
export function readSheetOptions({ formats, format, settings, start }: {
  formats: SheetFormats
  format: SheetFormat | null
  settings: SheetSettings
  start: string
}): { options: SheetOptions; perPage: number | null; problems: SheetProblems } {
  const id = format?.id ?? OWN_FORMAT
  const own = format ? null : readOwnSheet(settings.own, formats.own)
  const perPage = labelsPerPage(format ?? own?.measures ?? null)
  const problems: SheetProblems = { ...own?.problems }
  const shift = settings.shifts[id] ?? NO_SHIFT
  for (const [field, text] of [["shift_right", shift.right], ["shift_down", shift.down]] as const) {
    const steps = toNumber(text || "0") * 10
    const problem = numberProblem(text || "0", { min: -formats.max_shift, max: formats.max_shift })
      ?? (Math.abs(steps - Math.round(steps)) > 1e-6 ? { code: "tenth" } : null)
    if (problem) problems[field] = problem
  }
  const wantsStart = perPage !== null && perPage > 1
  if (wantsStart) {
    const problem = numberProblem(start, { whole: true, min: 1, max: perPage })
    if (problem) problems.start = problem
  }
  return {
    options: {
      format: id,
      ...(own && { own: own.measures }),
      start: wantsStart ? toNumber(start) : 1,
      shift_right: toNumber(shift.right || "0"),
      shift_down: toNumber(shift.down || "0"),
    },
    perPage,
    problems,
  }
}

/** The labels that fill this many sheets, when the first one starts at a later label. */
export const labelsOnSheets = (sheets: number, perPage: number, start: number) => sheets * perPage - (start - 1)

/** The most sheets a batch can fill. */
export const maxSheets = (perPage: number, start: number) => Math.max(1, Math.floor((MAX_BATCH + start - 1) / perPage))
