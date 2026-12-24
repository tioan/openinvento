import { createElement, useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { BoxIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { getSmallPhotoUrl } from "@/utils/api/base"
import { getArticleIcon } from "@/utils/article-icons"

import { missingKinds, reportsApi, type IncompleteEntry, type MissingKind } from "./api"

// How many entries are shown at first and added by "Show more".
const PAGE_SIZE = 100

export default function ReportsPage() {
  const { t } = useTranslation()
  const { selectedInventoryUuid } = useSelectedInventory()

  return (
    <BaseScreen title={t("modules.reports.name")} description={t("reports.pageDescription")}>
      {selectedInventoryUuid ? (
        // A new report per inventory, so one inventory's entries never show under another.
        <IncompleteReport key={selectedInventoryUuid} inventory={selectedInventoryUuid} />
      ) : (
        <p className="text-sm text-muted-foreground">{t("search.noInventory")}</p>
      )}
    </BaseScreen>
  )
}

/** Articles and boxes that lack an image, a category or a location, one kind at a time. */
function IncompleteReport({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const [entries, setEntries] = useState<IncompleteEntry[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [kind, setKind] = useState<MissingKind>("image")
  const [limit, setLimit] = useState(PAGE_SIZE)

  useEffect(() => {
    let active = true
    reportsApi.incomplete(inventory)
      .then((loaded) => { if (active) setEntries(loaded) })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [inventory])

  const shown = (entries ?? []).filter((entry) => entry.missing.includes(kind))

  return (
    <section className="flex flex-col gap-4">
      <div>
        <h2 className="text-lg font-semibold">{t("reports.incomplete.title")}</h2>
        <p className="text-sm text-muted-foreground">{t("reports.incomplete.description")}</p>
      </div>
      {failed ? (
        <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{t("reports.loadError")}</p>
      ) : entries === null ? (
        <p className="text-sm text-muted-foreground">{t("reports.loading")}</p>
      ) : (
        <>
          <div className="flex flex-wrap gap-2" role="group" aria-label={t("reports.incomplete.title")}>
            {missingKinds.map((value) => (
              <Button
                key={value}
                type="button"
                variant={value === kind ? "default" : "outline"}
                aria-pressed={value === kind}
                onClick={() => { setKind(value); setLimit(PAGE_SIZE) }}
              >
                {t(`reports.incomplete.missing.${value}`)}
                <span className="tabular-nums opacity-70">{entries.filter((entry) => entry.missing.includes(value)).length}</span>
              </Button>
            ))}
          </div>
          {shown.length === 0 ? (
            <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("reports.incomplete.empty")}</div>
          ) : (
            <ul className="overflow-hidden rounded-xl border bg-card">
              {shown.slice(0, limit).map((entry) => <EntryRow key={entry.uuid} entry={entry} />)}
            </ul>
          )}
          {shown.length > limit && (
            <Button type="button" variant="outline" className="self-center" onClick={() => setLimit((current) => current + PAGE_SIZE)}>
              {t("reports.showMore")}
            </Button>
          )}
        </>
      )}
    </section>
  )
}

function EntryRow({ entry }: { entry: IncompleteEntry }) {
  const { t } = useTranslation()
  const imageUrl = getSmallPhotoUrl(entry.image)
  const kind = entry.type === "box" ? t("search.types.box") : null
  const details = [kind, entry.location.join(" › ")].filter(Boolean).join(" · ")

  return (
    <li className="border-b last:border-b-0">
      <Link to={entry.type === "box" ? `/app/boxes/${entry.uuid}` : `/app/articles/${entry.uuid}`} className="flex items-center gap-3 p-3 transition-colors hover:bg-muted/50">
        <span className="grid size-10 shrink-0 place-items-center overflow-hidden rounded-xl bg-primary/10 text-primary">
          {imageUrl
            ? <img src={imageUrl} alt="" loading="lazy" className="size-full object-cover" />
            : createElement(entry.type === "box" ? BoxIcon : getArticleIcon(entry.icon), { className: "size-5" })}
        </span>
        <span className="min-w-0">
          <span className="block truncate font-medium">{entry.name}</span>
          {details && <span className="block break-words text-sm text-muted-foreground">{details}</span>}
        </span>
      </Link>
    </li>
  )
}
