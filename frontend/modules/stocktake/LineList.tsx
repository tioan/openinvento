import { useMemo, useState } from "react"
import { ArchiveIcon, BoxIcon, CheckIcon, PackageCheckIcon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { joinPath, type Line } from "./api"
import { FILTERS, groupLines, isOpen, openInBox, type Filter } from "./lines"

const FILTER_NAMES = Object.keys(FILTERS) as Filter[]

type LineListProps = {
  lines: Line[]
  running: boolean
  here: string | null
  // The entries that are being sent.
  busy: ReadonlySet<string>
  onTick: (line: Line) => void
  onTakeBack: (line: Line) => void
  /** Everything in a box is there. */
  onAllThere: (name: string, lines: Line[]) => void
}

/** What was checked, by place, with a tick for each line while it is running. */
export default function LineList({ lines, running, here, busy, onTick, onTakeBack, onAllThere }: LineListProps) {
  const { t, i18n } = useTranslation()
  const [filter, setFilter] = useState<Filter>("open")
  const [query, setQuery] = useState("")
  const boxNames = useMemo(() => new Map(lines.filter((line) => line.type === "box").map((line) => [line.entry, line.name])), [lines])
  const groups = useMemo(() => {
    const text = query.trim().toLocaleLowerCase()
    return groupLines(lines.filter((line) => FILTERS[filter](line)
      && (!text || line.name.toLocaleLowerCase().includes(text) || line.identifier.toLocaleLowerCase().includes(text))), here)
  }, [lines, filter, query, here])
  const label = (name: Filter) => t(`stocktake.filters.${name === "open" && !running ? "missing" : name}`)
  const when = (value: string) => new Date(value).toLocaleString(i18n.language, { dateStyle: "short", timeStyle: "short" })

  /** What is to be said about a line besides its name. */
  function notes(line: Line) {
    const found = line.found_at && (line.found_by
      ? t("stocktake.foundBy", { name: line.found_by.name, time: when(line.found_at) })
      : t("stocktake.foundAt", { time: when(line.found_at) }))
    return [
      line.identifier,
      found,
      line.found_how === "place" && t("stocktake.foundAsPlace"),
      line.elsewhere && t("stocktake.seenIn", { place: line.seen_in_name }),
      !line.expected && t("stocktake.unexpected"),
      !isOpen(line) && line.state !== "found" && t(`stocktake.states.${line.state}`),
    ].filter(Boolean).join(" · ")
  }

  return (
    <section className="grid gap-4" aria-label={t("stocktake.list")}>
      <div className="flex flex-wrap items-center gap-2">
        {FILTER_NAMES.map((name) => (
          <Button key={name} type="button" size="sm" variant={filter === name ? "default" : "outline"} aria-pressed={filter === name} data-filter={name} onClick={() => setFilter(name)}>
            {label(name)} {lines.filter(FILTERS[name]).length.toLocaleString(i18n.language)}
          </Button>
        ))}
        <Input type="search" name="stocktake-search" className="min-w-40 flex-1" aria-label={t("stocktake.search")} placeholder={t("stocktake.search")} value={query} onChange={(event) => setQuery(event.target.value)} />
      </div>

      {groups.length === 0 && (
        <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">
          {t(query.trim() ? "stocktake.nothing.search" : `stocktake.nothing.${filter === "open" && !running ? "missing" : filter}`)}
        </p>
      )}

      {groups.map((group) => {
        const box = group.place ? boxNames.get(group.place) : undefined
        const open = running && group.place && box !== undefined ? openInBox(group.place, lines) : []
        return (
          <div key={group.place ?? ""} className="overflow-hidden rounded-xl border" data-group={group.place ?? ""}>
            <div className="flex flex-wrap items-center justify-between gap-2 border-b bg-muted/40 px-3 py-2">
              <h2 className="min-w-0 text-sm font-medium wrap-anywhere">{group.path.length ? joinPath(group.path) : t("stocktake.noPlace")}</h2>
              {open.length > 0 && (
                <Button type="button" size="sm" variant="outline" className="h-auto min-h-8 whitespace-normal" onClick={() => onAllThere(box ?? "", open)}>
                  <PackageCheckIcon />{t("stocktake.allThere.button")}
                </Button>
              )}
            </div>
            <ul className="divide-y">
              {group.lines.map((line) => {
                const Icon = line.type === "box" ? BoxIcon : ArchiveIcon
                const found = line.found_at !== null
                const name = <span className="block font-medium wrap-anywhere">{line.name}</span>
                return (
                  <li key={line.id} data-line={line.entry} data-state={line.state} className="flex items-center gap-3 px-3 py-2 text-sm">
                    <Icon className="size-4 shrink-0 text-muted-foreground" />
                    <div className="min-w-0 flex-1">
                      {line.state === "deleted" ? name : (
                        <Link to={`/app/${line.type === "box" ? "boxes" : "articles"}/${line.entry}`} className="hover:text-primary">{name}</Link>
                      )}
                      <span className="block text-xs wrap-anywhere text-muted-foreground">{notes(line)}</span>
                    </div>
                    {running ? line.state !== "deleted" && (
                      <Button
                        type="button" size="icon" variant={found ? "default" : "outline"} className="size-10 shrink-0" aria-pressed={found} disabled={busy.has(line.entry)}
                        aria-label={t("stocktake.tick", { name: line.name })} title={t("stocktake.tick", { name: line.name })}
                        onClick={() => found ? onTakeBack(line) : onTick(line)}
                      >
                        {found && <CheckIcon />}
                      </Button>
                    ) : found && <CheckIcon className="size-4 shrink-0 text-emerald-600 dark:text-emerald-500" />}
                  </li>
                )
              })}
            </ul>
          </div>
        )
      })}
    </section>
  )
}
