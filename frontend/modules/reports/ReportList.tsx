import { createElement, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { ArchiveIcon, BoxIcon, DoorOpenIcon } from "lucide-react"

import { SelectionCheckbox } from "@/components/bulk/SelectionCheckbox"
import { EntrySelection } from "@/components/inventory/shared/EntrySelection"
import { Button } from "@/components/ui/button"
import { useCardSelection } from "@/hooks/use-entry-selection"
import { getSmallPhotoUrl } from "@/utils/api/base"
import { getArticleIcon } from "@/utils/article-icons"

import type { ReportEntry } from "./api"

// How many entries are shown at first and added by "Show more".
const PAGE_SIZE = 100
const PAGES = { area: "areas", shelf: "shelves", box: "boxes", article: "articles" }
const ICONS = { area: DoorOpenIcon, shelf: ArchiveIcon, box: BoxIcon }

/** Entries under a heading, or without one. `note` says why an entry is there. */
export type ReportSection = { key: string; title?: string; rows: { key: string; entry: ReportEntry; note?: string }[] }

type Props = {
  title: string
  description: string
  /** Null while they load. */
  sections: ReportSection[] | null
  failed: boolean
  empty: string
  /** Buttons to choose what the report shows. */
  children?: ReactNode
}

/** One report: what it is about, and its entries, which can be selected to do something about them. */
export function ReportList({ title, description, sections, failed, empty, children }: Props) {
  const { t } = useTranslation()
  const [limit, setLimit] = useState(PAGE_SIZE)

  const total = sections?.reduce((sum, { rows }) => sum + rows.length, 0) ?? 0
  const starts = (sections ?? []).map((_, index, all) => all.slice(0, index).reduce((sum, { rows }) => sum + rows.length, 0))
  // A group begins within the limit or isn't shown yet, but it is never cut.
  const shown = (sections ?? [])
    .filter((_, index) => starts[index] < limit)
    .map((section) => section.title ? section : { ...section, rows: section.rows.slice(0, limit) })
  const shownRows = shown.flatMap(({ rows }) => rows)
  // An entry can be there several times.
  const entries = [...new Map(shownRows.map(({ entry }) => [entry.uuid, entry])).values()]

  return (
    <section className="flex flex-col gap-4">
      <div>
        <h2 className="text-lg font-semibold">{title}</h2>
        <p className="text-sm text-muted-foreground">{description}</p>
      </div>
      {children}
      {failed ? (
        <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{t("reports.loadError")}</p>
      ) : sections === null ? (
        <p className="text-sm text-muted-foreground">{t("reports.loading")}</p>
      ) : (
        <div>
          <EntrySelection entries={entries} places>
            {total === 0 ? (
              <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{empty}</div>
            ) : (
              <div className="grid gap-4">
                {shown.map((section) => (
                  <div key={section.key} className="grid gap-2">
                    {section.title && <h3 className="text-sm font-medium wrap-anywhere">{section.title}</h3>}
                    <ul className="overflow-hidden rounded-xl border bg-card">
                      {section.rows.map(({ key, entry, note }) => <EntryRow key={key} entry={entry} note={note} />)}
                    </ul>
                  </div>
                ))}
              </div>
            )}
            {shownRows.length < total && (
              <Button type="button" variant="outline" className="mx-auto mt-4 flex" onClick={() => setLimit((current) => current + PAGE_SIZE)}>
                {t("reports.showMore")}
              </Button>
            )}
          </EntrySelection>
        </div>
      )}
    </section>
  )
}

function EntryRow({ entry, note }: { entry: ReportEntry; note?: string }) {
  const { t } = useTranslation()
  const selection = useCardSelection(entry.uuid, entry.type)
  const imageUrl = getSmallPhotoUrl(entry.image)
  const kind = entry.type === "article" ? null : t(`search.types.${entry.type}`)
  const details = [kind, entry.location.join(" › ")].filter(Boolean).join(" · ")
  const className = "flex items-center gap-3 p-3 transition-colors hover:bg-muted/50"
  const content = (
    <>
      <span className="grid size-10 shrink-0 place-items-center overflow-hidden rounded-xl bg-primary/10 text-primary">
        {imageUrl
          ? <img src={imageUrl} alt="" loading="lazy" className="size-full object-cover" />
          : createElement(entry.type === "article" ? getArticleIcon(entry.icon) : ICONS[entry.type], { className: "size-5" })}
      </span>
      <span className="min-w-0">
        <span className="block truncate font-medium">{entry.name}</span>
        {note && <span className="block text-sm wrap-anywhere">{note}</span>}
        {details && <span className="block text-sm wrap-anywhere text-muted-foreground">{details}</span>}
      </span>
    </>
  )

  return (
    <li className="border-b last:border-b-0">
      {selection ? (
        <div
          className={`cursor-pointer ${selection.selected ? "bg-primary/10 " : ""}${className}`}
          onMouseDown={(event) => { if (event.shiftKey) event.preventDefault() }} onClick={(event) => selection.toggle(event.shiftKey)}
        >
          <SelectionCheckbox selection={selection} name={entry.name} />{content}
        </div>
      ) : <Link to={`/app/${PAGES[entry.type]}/${entry.uuid}`} className={className}>{content}</Link>}
    </li>
  )
}
