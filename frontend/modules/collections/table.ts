/** What the table of a public collection shows and how it is sorted, see dev-docs/public-rooms-and-table.md. */

export type Status = "available" | "lent_out"

export const COLUMNS = ["name", "room", "tags", "status"] as const
export type Column = (typeof COLUMNS)[number]

/** Without one, the rows keep the order of the cards. */
export type Sort = { column: Column; descending: boolean } | null

export type TableRow = {
  id: string
  name: string
  // What the room column says, and the path it is sorted by. A kit can be in several rooms.
  rooms: { label: string; path: string }[]
  tags: string[]
  status: Status | null
}

/** In the address: a column, or "-" and a column for the other direction. */
export function readSort(value: string | null): Sort {
  const descending = value?.startsWith("-") ?? false
  const column = (descending ? value?.slice(1) : value) as Column
  return COLUMNS.includes(column) ? { column, descending } : null
}

export const sortParam = (sort: Sort) => sort && `${sort.descending ? "-" : ""}${sort.column}`

/** A click on a heading goes up, the next one down, the third one ends the sorting. */
export function nextSort(sort: Sort, column: Column): Sort {
  if (sort?.column !== column) return { column, descending: false }
  return sort.descending ? null : { column, descending: true }
}

export const readStatus = (value: string | null): Status | null => value === "available" || value === "lent_out" ? value : null

/** What a row is sorted by in a column, or "" if it has nothing there. */
function textOf(row: TableRow, column: Column) {
  if (column === "name") return row.name
  if (column === "room") return row.rooms.map(({ path }) => path).join(", ")
  if (column === "tags") return row.tags.join(", ")
  return row.status ?? ""
}

/** Rows without a value are last in both directions, and equal ones are sorted by name. */
export function sortRows<Row extends TableRow>(rows: Row[], sort: Sort, language: string): Row[] {
  if (!sort) return rows
  const { compare } = new Intl.Collator(language, { numeric: true })
  return [...rows].sort((one, other) => {
    const [first, second] = [textOf(one, sort.column), textOf(other, sort.column)]
    if (!first !== !second) return first ? -1 : 1
    return (sort.descending ? -1 : 1) * compare(first, second) || compare(one.name, other.name)
  })
}

/** A column without a value in any row isn't shown. */
export const shownColumns = (rows: TableRow[]) => COLUMNS.filter((column) => column === "name" || rows.some((row) => textOf(row, column)))
