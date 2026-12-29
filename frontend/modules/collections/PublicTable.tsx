import { useId, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { ArrowDownIcon, ArrowUpIcon, PackageOpenIcon, SlidersHorizontalIcon, XIcon } from "lucide-react"

import type { FilterOption } from "@/components/filtered-list/filters"
import { VisitorNote } from "@/components/notes"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger } from "@/components/ui/select"
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet"
import { useIsMobile } from "@/hooks/use-mobile"
import { getPublicOfferView } from "@/slots/slot-manager"

import type { PublicOffer } from "./api"
import Availability from "./Availability"
import { CountedName, PieceName } from "./Pieces"
import RequestButton, { type Requesting } from "./RequestButton"
import { sharedNote } from "./grouping"
import { kitContents, labelled } from "./request-items"
import { COLUMNS, nextSort, sortParam, type Column, type Sort, type Status, type TableRow } from "./table"

export type PublicRow = TableRow & { offer: PublicOffer }

export type TableFilters = {
  name: string
  onName: (name: string) => void
  rooms: FilterOption[]
  chosenRooms: string[]
  onRooms: (keys: string[]) => void
  tags: FilterOption[]
  chosenTags: string[]
  onTags: (keys: string[]) => void
  status: Status | null
  // How many rows each status would show.
  statusCounts: Record<Status, number>
  onStatus: (status: Status | null) => void
  // Whether any of them narrows the list.
  active: boolean
  onReset: () => void
}

type Props = {
  // Each row on its own, or the ones of identical entries together.
  groups: PublicRow[][]
  columns: Column[]
  sort: Sort
  onSort: (sort: Sort) => void
  filters: TableFilters
  // What the offers of the page have in common, missing while none are shown.
  offers: object | null
  // Missing while visitors can't ask to borrow entries.
  requesting?: (offer: PublicOffer) => Requesting
}

const STATUSES: Status[] = ["available", "lent_out"]

function useColumnLabel() {
  const { t } = useTranslation()
  const keys: Record<Column, string> = {
    name: "collections.table.name", room: "filteredList.room", tags: "filteredList.tag", status: "collections.table.status",
  }
  return (column: Column) => t(keys[column])
}

function NameFilter({ filters }: { filters: TableFilters }) {
  const { t } = useTranslation()
  return (
    <Input
      type="search" className="h-7 min-w-32 font-normal text-foreground" value={filters.name} placeholder={t("collections.table.filterName")}
      aria-label={t("collections.table.filterName")} onChange={(event) => filters.onName(event.target.value)}
    />
  )
}

// className: its width. Fixed in the table, so that the columns don't move with what is chosen.
type MultiProps = { label: string; options: FilterOption[]; chosen: string[]; onChange: (keys: string[]) => void; className: string }

/** A list to choose several from, saying what is chosen. */
function MultiFilter({ label, options, chosen, onChange, className }: MultiProps) {
  const { t } = useTranslation()
  const names = options.filter(({ key }) => chosen.includes(key)).map(({ name }) => name)
  return (
    <Select multiple value={chosen} onValueChange={(keys) => onChange(keys as string[])}>
      <SelectTrigger size="sm" className={`${className} font-normal text-foreground`} aria-label={label}>
        <span className="truncate">{names.length > 0 ? names.join(", ") : t("filteredList.all")}</span>
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false} align="start" className="max-h-[min(var(--available-height),24rem)]">
        {options.map(({ key, name, count }) => (
          <SelectItem key={key} value={key} label={name}>
            <span className="truncate">{name}</span><span className="text-muted-foreground">({count})</span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

type ChoiceProps = { label: string; value: string; options: { value: string; label: string }[]; onChange: (value: string) => void }

/** A list to choose one from. */
function Choice({ label, value, options, onChange }: ChoiceProps) {
  return (
    <Select value={value} onValueChange={(next) => onChange(String(next))}>
      <SelectTrigger size="sm" className="w-full min-w-24 font-normal text-foreground" aria-label={label}>
        <span className="truncate">{options.find((option) => option.value === value)?.label}</span>
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false} align="start">
        {options.map((option) => <SelectItem key={option.value} value={option.value} label={option.label}>{option.label}</SelectItem>)}
      </SelectContent>
    </Select>
  )
}

function StatusFilter({ filters }: { filters: TableFilters }) {
  const { t } = useTranslation()
  const names: Record<Status, string> = { available: t("collections.public.available"), lent_out: t("collections.public.lentOut") }
  return (
    <Choice
      label={t("collections.table.status")} value={filters.status ?? "all"}
      options={[{ value: "all", label: t("filteredList.all") }, ...STATUSES.map((status) => ({ value: status, label: `${names[status]} (${filters.statusCounts[status]})` }))]}
      onChange={(value) => filters.onStatus(value === "all" ? null : value as Status)}
    />
  )
}

function ResetButton({ filters }: { filters: TableFilters }) {
  const { t } = useTranslation()
  return (
    <Button type="button" size="sm" variant="ghost" disabled={!filters.active} onClick={filters.onReset}>
      <XIcon />{t("filteredList.reset")}
    </Button>
  )
}

/** Whether the rows are identical entries, which are shown below a common name. */
const isGroup = (rows: PublicRow[]) => !!rows[0].offer.group

function GroupName({ rows }: { rows: PublicRow[] }) {
  return <CountedName name={rows[0].name} entries={rows.map(({ offer }) => offer)} />
}

/** What all rows of a group say about borrowing them, or null if they differ. Rows that aren't a group say it themselves. */
const groupNote = (rows: PublicRow[]) => isGroup(rows) ? sharedNote(rows.map(({ offer }) => offer)) : null

/** The name of a row, with what is in a kit, its note unless the group says it, and what it is offered for below. A piece of a group has its identifier. */
function Name({ row, offers, piece, noted }: { row: PublicRow; offers: object | null; piece: boolean; noted: boolean }) {
  const { t, i18n } = useTranslation()
  const OfferView = getPublicOfferView()?.component
  return (
    <>
      <span className="flex items-center gap-1.5 font-medium break-words">
        {row.offer.items && <PackageOpenIcon className="size-4 shrink-0 text-muted-foreground" />}
        {piece ? <PieceName entry={row.offer} /> : <span><CountedName name={row.name} entries={[row.offer]} /></span>}
      </span>
      {row.offer.items && (
        <span className="block font-normal break-words text-muted-foreground">{t("collections.kits.contents", { items: kitContents(i18n.language, row.offer.items) })}</span>
      )}
      {noted && <VisitorNote clamp text={row.offer.note} />}
      {OfferView && offers && row.offer.offer && <OfferView name={labelled(row.offer)} page={offers} offer={row.offer.offer} compact />}
    </>
  )
}

const roomsOf = (row: PublicRow) => row.rooms.map(({ label }) => label).join(", ")

function Nothing() {
  const { t } = useTranslation()
  return <p className="p-6 text-center text-muted-foreground">{t("collections.table.nothing")}</p>
}

/** A table with a row of filters below the headings. */
function WideTable({ groups, columns, sort, onSort, filters, offers, requesting }: Props) {
  const { t } = useTranslation()
  const labelOf = useColumnLabel()
  const controls: Record<Column, ReactNode> = {
    name: <NameFilter filters={filters} />,
    room: <MultiFilter className="w-40" label={t("filteredList.room")} options={filters.rooms} chosen={filters.chosenRooms} onChange={filters.onRooms} />,
    tags: <MultiFilter className="w-48" label={t("filteredList.tag")} options={filters.tags} chosen={filters.chosenTags} onChange={filters.onTags} />,
    status: <StatusFilter filters={filters} />,
  }
  const tableRow = (row: PublicRow, piece: boolean, noted: boolean) => (
    <tr key={row.id} className="align-top hover:bg-muted/50">
      <th scope="row" className={`min-w-40 py-2 pr-3 font-normal ${piece ? "pl-7" : "pl-3"}`}><Name row={row} offers={offers} piece={piece} noted={noted} /></th>
      {columns.includes("room") && <td className="px-3 py-2 break-words">{roomsOf(row)}</td>}
      {columns.includes("tags") && <td className="px-3 py-2 break-words">{row.tags.join(", ")}</td>}
      {columns.includes("status") && <td className="px-3 py-2 whitespace-nowrap"><Availability status={row.status} /></td>}
      <td className="px-2 py-1.5 text-right">{requesting && <RequestButton name={labelled(row.offer)} requesting={requesting(row.offer)} />}</td>
    </tr>
  )
  return (
    <div className="overflow-x-auto rounded-xl border">
      <table className="w-full text-left text-sm">
        <thead className="bg-muted/40 text-xs text-muted-foreground">
          <tr>
            {columns.map((column) => {
              const direction = sort?.column !== column ? undefined : sort.descending ? "descending" : "ascending"
              return (
                <th key={column} scope="col" aria-sort={direction} className="px-1 pt-1 font-medium whitespace-nowrap">
                  <Button type="button" size="sm" variant="ghost" onClick={() => onSort(nextSort(sort, column))}>
                    {labelOf(column)}{direction === "ascending" ? <ArrowUpIcon /> : direction === "descending" ? <ArrowDownIcon /> : null}
                  </Button>
                </th>
              )
            })}
            {requesting ? <th scope="col"><span className="sr-only">{t("collections.table.request")}</span></th> : <td />}
          </tr>
          <tr>
            {columns.map((column) => <td key={column} className="px-2 pb-2 align-top">{controls[column]}</td>)}
            <td className="px-2 pb-2 text-right align-top whitespace-nowrap"><ResetButton filters={filters} /></td>
          </tr>
        </thead>
        {groups.map((rows) => (
          <tbody key={rows[0].offer.group ?? rows[0].id} className="divide-y border-t first-of-type:border-t-0">
            {isGroup(rows) && (
              <tr className="bg-muted/30">
                <th scope="rowgroup" colSpan={columns.length + 1} className="px-3 py-2 font-medium break-words">
                  <GroupName rows={rows} />
                  <VisitorNote clamp text={groupNote(rows) ?? ""} />
                </th>
              </tr>
            )}
            {rows.map((row) => tableRow(row, isGroup(rows), groupNote(rows) === null))}
          </tbody>
        ))}
      </table>
      {groups.length === 0 && <Nothing />}
    </div>
  )
}

/** A labelled filter in the sheet of the compact list. */
function Field({ label, children }: { label: string; children: ReactNode }) {
  const id = useId()
  return (
    <div className="grid gap-1" role="group" aria-labelledby={id}>
      <span id={id} className="text-sm font-medium">{label}</span>
      {children}
    </div>
  )
}

/** For phones: a list, with the filters and the order in a sheet. */
function CompactList({ groups, columns, sort, onSort, filters, offers, requesting }: Props) {
  const { t } = useTranslation()
  const labelOf = useColumnLabel()
  const orders = [
    { value: "default", label: t("collections.table.defaultOrder"), sort: null as Sort },
    ...COLUMNS.filter((column) => columns.includes(column)).flatMap((column) => [false, true].map((descending) => ({
      value: sortParam({ column, descending }) ?? "",
      label: t(`collections.table.${descending ? "descending" : "ascending"}`, { column: labelOf(column) }),
      sort: { column, descending } as Sort,
    }))),
  ]
  const chosen = [filters.chosenRooms.length > 0, filters.chosenTags.length > 0, filters.status !== null].filter(Boolean).length
  const entry = (row: PublicRow, piece: boolean, noted: boolean) => {
    const details = [roomsOf(row), row.tags.join(", ")].filter(Boolean).join(" · ")
    return (
      <div className="flex items-start justify-between gap-3">
        <div className="grid min-w-0 gap-0.5">
          <div><Name row={row} offers={offers} piece={piece} noted={noted} /></div>
          {details && <p className="break-words text-muted-foreground">{details}</p>}
          <Availability status={row.status} />
        </div>
        {requesting && <RequestButton name={labelled(row.offer)} requesting={requesting(row.offer)} className="shrink-0" />}
      </div>
    )
  }
  return (
    <div className="grid gap-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-40 flex-1"><NameFilter filters={filters} /></div>
        <Sheet>
          <SheetTrigger render={(
            <Button type="button" size="sm" variant="outline">
              <SlidersHorizontalIcon />{t("collections.table.filterAndSort")}{chosen > 0 && ` (${chosen})`}
            </Button>
          )} />
          <SheetContent side="bottom" className="max-h-[85dvh] w-full overflow-y-auto rounded-t-xl p-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
            <SheetHeader className="p-0"><SheetTitle className="pr-10">{t("collections.table.filterAndSort")}</SheetTitle></SheetHeader>
            <div className="grid gap-3">
              {columns.includes("room") && (
                <Field label={t("filteredList.room")}><MultiFilter className="w-full" label={t("filteredList.room")} options={filters.rooms} chosen={filters.chosenRooms} onChange={filters.onRooms} /></Field>
              )}
              {columns.includes("tags") && (
                <Field label={t("filteredList.tag")}><MultiFilter className="w-full" label={t("filteredList.tag")} options={filters.tags} chosen={filters.chosenTags} onChange={filters.onTags} /></Field>
              )}
              {columns.includes("status") && <Field label={t("collections.table.status")}><StatusFilter filters={filters} /></Field>}
              <Field label={t("collections.table.sortBy")}>
                <Choice
                  label={t("collections.table.sortBy")} value={sortParam(sort) ?? "default"} options={orders}
                  onChange={(value) => onSort(orders.find((order) => order.value === value)?.sort ?? null)}
                />
              </Field>
              <div className="justify-self-start"><ResetButton filters={filters} /></div>
            </div>
          </SheetContent>
        </Sheet>
      </div>
      <ul className="divide-y rounded-xl border empty:hidden">
        {groups.map((rows) => isGroup(rows) ? (
          <li key={rows[0].offer.group} className="grid gap-2 p-3">
            <p className="font-medium break-words"><GroupName rows={rows} /></p>
            <VisitorNote clamp text={groupNote(rows) ?? ""} />
            <ul className="divide-y border-l pl-3">
              {rows.map((row) => <li key={row.id} className="py-2 first:pt-0 last:pb-0">{entry(row, true, groupNote(rows) === null)}</li>)}
            </ul>
          </li>
        ) : (
          <li key={rows[0].id} className="p-3">{entry(rows[0], false, true)}</li>
        ))}
      </ul>
      {groups.length === 0 && <Nothing />}
    </div>
  )
}

/** The entries and kits of a public collection as a table, on phones as a compact list. */
export default function PublicTable(props: Props) {
  return useIsMobile() ? <CompactList {...props} /> : <WideTable {...props} />
}
