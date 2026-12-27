import { deleteData, fetchData, postData } from "./base"
import type { LabelCodeGrouping, LabelLayout } from "./inventory"

/** Label codes that were printed in advance. Each gets its entry when it is scanned for the first time. */
export type LabelBatch = {
  uuid: string
  inventory: string
  created_at: string
  // The name of who created it, or null if the account is gone.
  created_by: string | null
  count: number
  assigned: number
  unassigned: number
  note: string
}

/** Where the labels are on a page, in mm. pitch is the distance from the start of one label to the start of the next. */
export type SheetMeasures = {
  page_width: number
  page_height: number
  columns: number
  rows: number
  label_width: number
  label_height: number
  left: number
  top: number
  pitch_x: number
  pitch_y: number
}

export type SheetFormat = SheetMeasures & {
  id: string
  // Sticker sheets, rolls with one label per page, and plain paper with cut marks.
  kind: "sheet" | "roll" | "paper"
  name: string
  // Formats of other makers with about the same measures.
  similar: string[]
  // Whether somebody has tried the measures on paper.
  measured: boolean
}

export type SheetFormats = {
  formats: SheetFormat[]
  // The smallest and largest value of each measure of an own format.
  own: Partial<Record<keyof SheetMeasures, { min: number; max: number }>>
  // How far a print can be moved, in mm.
  max_shift: number
}

/** How labels go onto sticker sheets, rolls or plain paper. */
export type SheetOptions = {
  // The id of a format, or "own" for the measures in own.
  format: string
  own?: SheetMeasures
  // The first free label of the first page, counted by rows from 1.
  start: number
  shift_right: number
  shift_down: number
}

export type TapeOptions = { media: string; layout: LabelLayout; grouping?: LabelCodeGrouping }

/** The most codes in a batch, as on the server. */
export const MAX_BATCH = 500
export const MAX_NOTE = 200

const base = "/api/codes/batches"

export const labelBatchesApi = {
  list: (inventory: string) => fetchData<LabelBatch[]>(`${base}/?inventory=${encodeURIComponent(inventory)}`),
  create: (batch: { inventory: string; count: number; note: string }) => postData<LabelBatch>(`${base}/`, batch),
  // Deletes the free codes. Assigned ones stay with their entries.
  remove: (uuid: string) => deleteData<void>(`${base}/${uuid}/`),
  /** A PDF with all free codes. */
  sheet: (uuid: string, sheet: SheetOptions, grouping?: LabelCodeGrouping) =>
    postData<Blob>(`${base}/${uuid}/sheet/`, { paper: "sheet", sheet, grouping }),
  /** Free codes for tape, one as PNG, several as ZIP. next is where the next part starts, or null after the last one. */
  tape: async (uuid: string, options: TapeOptions, after: number | null) => {
    let next: number | null = null
    const file = await postData<Blob>(`${base}/${uuid}/sheet/`, { paper: "tape", ...options, ...(after === null ? {} : { after }) }, {
      onResponse: (response) => {
        const header = response.headers.get("X-Next-After")
        next = header ? Number(header) : null
      },
    })
    return { file, next: next as number | null }
  },
  formats: () => fetchData<SheetFormats>("/api/codes/sheet-formats/"),
  testPage: (sheet: SheetOptions) => postData<Blob>("/api/codes/sheet-test/", { sheet }),
}
