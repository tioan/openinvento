import { ArrowDownIcon, ArrowUpIcon, Columns3Icon } from "lucide-react"
import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { SelectionCheckbox } from "@/components/bulk/SelectionCheckbox"
import { Button } from "@/components/ui/button"
import { ResponsivePopover, ResponsivePopoverContent, ResponsivePopoverTrigger } from "@/components/ui/responsive-popover"
import { useCardSelection, useIsSelecting } from "@/hooks/use-entry-selection"
import { COLUMNS } from "@/hooks/use-table-columns"
import type { SearchFilters, SearchResult } from "@/utils/api/inventory"
import { dayText } from "@/utils/entry-status"
import { fieldValueText } from "@/utils/field-values"
import { getCategoryLabel, getFieldLabel } from "@/utils/i18n-labels"

type FieldColumns = SearchFilters["columns"]

function useColumnLabel(fields: FieldColumns) {
  const { t } = useTranslation()
  return (column: string) => {
    if (!column.startsWith("field.")) return t(`search.table.columns.${column}`)
    const key = column.slice("field.".length)
    return getFieldLabel({ key, label: fields.find((field) => field.key === key)?.label ?? key })
  }
}

type TableProps = {
  entries: SearchResult[]
  columns: string[]
  fields: FieldColumns
  // A column, or "-" and a column for the other direction, or empty.
  sort: string
  onSort: (sort: string) => void
  onOpen: (entry: SearchResult) => void
}

/** Search results as a table. A click on a heading sorts by it, a second one turns the order, a third one ends it. */
export function EntryTable({ entries, columns, fields, sort, onSort, onOpen }: TableProps) {
  const { t, i18n } = useTranslation()
  const labelOf = useColumnLabel(fields)
  const isSelecting = useIsSelecting()
  const nextSort = (column: string) => sort === column ? `-${column}` : sort === `-${column}` ? "" : column

  function text(column: string, value: unknown) {
    if (value === null || value === undefined || value === "") return ""
    if (typeof value === "boolean") return t(value ? "search.more.yes" : "search.more.no")
    if (Array.isArray(value)) return value.join(", ")
    if (column === "type") return t(`search.types.${String(value)}`)
    if (column === "status") return t(`entryStatus.names.${String(value)}`)
    if (column === "status_on") return dayText(String(value), i18n.language)
    if (column === "category") return getCategoryLabel(String(value))
    if (column === "created" || column === "updated") return new Date(String(value)).toLocaleDateString(i18n.language)
    if (column.startsWith("field.")) return fieldValueText(value, t, i18n.language)
    return typeof value === "number" ? value.toLocaleString(i18n.language) : String(value)
  }

  return (
    <div className="overflow-x-auto rounded-xl border">
      <table className="w-full text-left text-sm">
        <thead className="bg-muted/40 text-xs text-muted-foreground">
          <tr>
            {isSelecting && <td />}
            {["name", ...columns].map((column) => {
              const direction = sort === column ? "ascending" : sort === `-${column}` ? "descending" : undefined
              return (
                <th key={column} scope="col" aria-sort={direction} className="p-1 font-medium whitespace-nowrap">
                  <Button type="button" size="sm" variant="ghost" onClick={() => onSort(nextSort(column))}>
                    {labelOf(column)}{direction === "ascending" ? <ArrowUpIcon /> : direction === "descending" ? <ArrowDownIcon /> : null}
                  </Button>
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody className="divide-y">
          {entries.map((entry) => (
            <EntryRow key={entry.uuid} entry={entry} onOpen={onOpen}>
              {columns.map((column) => (
                <td key={column} className={`px-3 py-2 ${column === "description" ? "min-w-60" : "max-w-80 whitespace-nowrap"}`}>
                  <span className={column === "description" ? "line-clamp-2" : "block truncate"}>{text(column, entry.columns?.[column])}</span>
                </td>
              ))}
            </EntryRow>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** While entries are being selected, a click anywhere in the row selects the entry. */
function EntryRow({ entry, onOpen, children }: { entry: SearchResult; onOpen: (entry: SearchResult) => void; children: ReactNode }) {
  const { t } = useTranslation()
  const selection = useCardSelection(entry.uuid, entry.type)
  const status = entry.status !== "active" && <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-xs font-normal">{t(`entryStatus.names.${entry.status}`)}</span>
  if (!selection) return (
    <tr className="hover:bg-muted/50">
      <th scope="row" className="min-w-40 px-3 py-2 font-medium">
        <button type="button" className="text-left hover:underline" onClick={() => onOpen(entry)}>{entry.name}</button>{status}
      </th>
      {children}
    </tr>
  )
  return (
    <tr
      className={`cursor-pointer ${selection.selected ? "bg-primary/10" : "hover:bg-muted/50"}`}
      onMouseDown={(event) => { if (event.shiftKey) event.preventDefault() }} onClick={(event) => selection.toggle(event.shiftKey)}
    >
      <td className="pl-3"><SelectionCheckbox selection={selection} name={entry.name} className="block" /></td>
      <th scope="row" className="min-w-40 px-3 py-2 font-medium">{entry.name}{status}</th>
      {children}
    </tr>
  )
}

type ColumnsProps = { columns: string[]; fields: FieldColumns; onChange: (columns: string[]) => void }

export function ColumnCheckboxes({ columns, fields, onChange }: ColumnsProps) {
  const labelOf = useColumnLabel(fields)
  const all = [...COLUMNS, ...fields.map(({ key }) => `field.${key}`)]
  return all.map((column) => (
    <label key={column} className="flex cursor-pointer items-center gap-2 rounded-md px-1 py-1.5 text-sm hover:bg-muted">
      <input
        type="checkbox" className="size-4 accent-primary" checked={columns.includes(column)}
        // The columns stay in the order of this list.
        onChange={(event) => onChange(all.filter((other) => other === column ? event.target.checked : columns.includes(other)))}
      />
      {labelOf(column)}
    </label>
  ))
}

/** Chooses the columns of the table. */
export function ColumnChooser(props: ColumnsProps) {
  const { t } = useTranslation()
  return (
    <ResponsivePopover>
      <ResponsivePopoverTrigger render={<Button type="button" variant="outline"><Columns3Icon />{t("search.table.choose")}</Button>} />
      <ResponsivePopoverContent align="end" className="max-h-96 w-72 overflow-y-auto p-4" title={t("search.table.choose")}>
        <div className="grid gap-1 pt-3"><ColumnCheckboxes {...props} /></div>
      </ResponsivePopoverContent>
    </ResponsivePopover>
  )
}
