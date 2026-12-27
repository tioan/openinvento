import { useEffect, useState } from "react"
import { ClipboardCheckIcon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import type { SlotProps } from "@/slots/slot-manager"

import { stocktakeApi, type EntryChecks } from "./api"

/** On the page of an entry: when it was last checked, and for a place, a way to check it. */
export default function EntryChecksCard(props: SlotProps["entry-details"]) {
  // The page stays mounted when it changes to another entry. What is known about the old one must not stay.
  return <Checks key={props.entryUuid} {...props} />
}

function Checks({ entryUuid, entryType }: SlotProps["entry-details"]) {
  const { t, i18n } = useTranslation()
  const [checks, setChecks] = useState<EntryChecks | null>(null)

  useEffect(() => {
    let active = true
    // It only adds something to the page, so nothing is said if it can't be loaded.
    stocktakeApi.checks(entryUuid).then((loaded) => { if (active) setChecks(loaded) }).catch(() => undefined)
    return () => { active = false }
  }, [entryUuid])

  if (!checks) return null
  const { checked, missing, running } = checks
  const isPlace = entryType !== "article"
  if (!isPlace && !checked && !missing) return null
  const day = (value: string) => new Date(value).toLocaleDateString(i18n.language, { dateStyle: "medium" })
  const link = "text-primary underline-offset-4 hover:underline"

  return (
    <section className="flex flex-wrap items-center gap-3 rounded-xl border bg-muted/15 p-4 text-sm sm:p-5" aria-labelledby={`stocktake-${entryUuid}`}>
      <ClipboardCheckIcon className="size-5 shrink-0 text-muted-foreground" />
      <div className="grid min-w-48 flex-1 gap-1 wrap-anywhere">
        <h2 id={`stocktake-${entryUuid}`} className="font-semibold">{t("modules.stocktake.name")}</h2>
        {missing && (
          <p className="text-amber-700 dark:text-amber-500" data-check="missing">
            {t(missing.lost ? "stocktake.checks.lost" : "stocktake.checks.missing", { date: day(missing.at) })}{" "}
            <Link to={`/app/stocktake/${missing.stocktake.uuid}`} className={link}>{missing.stocktake.name}</Link>
          </p>
        )}
        {checked ? (
          <p data-check="checked">
            {t(checked.by ? "stocktake.checks.checkedBy" : "stocktake.checks.checked", { date: day(checked.at), name: checked.by?.name })}
            {checked.how === "place" && ` (${t("stocktake.foundAsPlace")})`}{" "}
            <Link to={`/app/stocktake/${checked.stocktake.uuid}`} className={link}>{checked.stocktake.name}</Link>
          </p>
        ) : !missing && <p className="text-muted-foreground" data-check="never">{t("stocktake.checks.never")}</p>}
      </div>
      {isPlace && (running || checks.can_start) && (
        <Link to={running ? `/app/stocktake/${running.uuid}` : `/app/stocktake?place=${entryUuid}`} className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
          {t(running ? "stocktake.checks.running" : "stocktake.checks.start")}
        </Link>
      )}
    </section>
  )
}
