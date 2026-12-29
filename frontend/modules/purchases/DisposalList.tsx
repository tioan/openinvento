import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { PlusIcon } from "lucide-react"

import { Button } from "@/components/ui/button"

import { purchasesApi, purchasesErrorMessage, type Disposal, type DisposalPage, type DisposalReason } from "./api"
import DisposalDialog from "./DisposalDialog"
import DisposalItems from "./DisposalItems"
import { disposalReasons } from "./disposals"
import { errorClass, selectClass } from "./styles"

type Props = { inventory: string; currency: string; canRecord: boolean }

/** Everything of an inventory that was given away, broke, got lost or was stolen. */
export default function DisposalList({ inventory, currency, canRecord }: Props) {
  const { t } = useTranslation()
  // A new object for every try, so the list can be loaded again after a change.
  const [wanted, setWanted] = useState<{ reason: DisposalReason | ""; page: number }>({ reason: "", page: 1 })
  const [shown, setShown] = useState<{ last: DisposalPage; disposals: Disposal[]; wanted: typeof wanted } | null>(null)
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    let active = true
    purchasesApi.disposals(inventory, wanted.reason, wanted.page).then((page) => {
      if (!active) return
      setShown((current) => {
        const before = wanted.page > 1 && current ? current.disposals : []
        // Something can have changed between two pages.
        return { last: page, disposals: [...new Map([...before, ...page.disposals].map((disposal) => [disposal.id, disposal])).values()], wanted }
      })
      setError(null)
    }).catch((err: unknown) => {
      if (active) setError(err)
    })
    return () => { active = false }
  }, [inventory, wanted])

  // After an error it is still the list of the filter before, and more of the new one doesn't belong to it.
  const sameFilter = shown?.wanted.reason === wanted.reason
  const reload = () => setWanted((current) => ({ ...current, page: 1 }))
  return (
    <div className="grid gap-4 text-sm">
      <Link to="/app/purchases" className="justify-self-start text-primary hover:underline">{t("purchases.backToList")}</Link>
      <h2 className="text-lg font-semibold">{t("purchases.disposals.title")}</h2>
      <p className="text-muted-foreground">{t("purchases.disposals.listHint")}</p>
      {error !== null && <p role="alert" className={errorClass}>{purchasesErrorMessage(error, t, "purchases.disposals.loadError")}</p>}
      <div className="flex flex-wrap items-center gap-3">
        {canRecord && <Button type="button" onClick={() => setAdding(true)}><PlusIcon />{t("purchases.disposals.add")}</Button>}
        <select className={`${selectClass} max-w-48`} aria-label={t("purchases.disposals.reason")} value={wanted.reason} onChange={(event) => setWanted({ reason: event.target.value as DisposalReason | "", page: 1 })}>
          <option value="">{t("purchases.disposals.allReasons")}</option>
          {disposalReasons.map((reason) => <option key={reason} value={reason}>{t(`purchases.disposals.reasons.${reason}`)}</option>)}
        </select>
      </div>
      {!shown ? error === null && <p className="text-muted-foreground">{t("purchases.loading")}</p> : shown.disposals.length === 0 ? (
        <p className="rounded-xl border border-dashed p-8 text-center text-muted-foreground">{t(shown.wanted.reason ? "purchases.nothingFound" : "purchases.disposals.none")}</p>
      ) : (
        <DisposalItems
          inventory={inventory} disposals={shown.disposals} canRecord={canRecord} withArticle onUndone={reload}
          onChanged={(changed) => setShown((current) => current && { ...current, disposals: current.disposals.map((disposal) => disposal.id === changed.id ? changed : disposal) })}
        />
      )}
      {shown && sameFilter && shown.last.page < shown.last.pages && (
        <Button type="button" variant="outline" className="justify-self-center" disabled={error === null && shown.wanted !== wanted} onClick={() => { setError(null); setWanted({ ...wanted, page: shown.last.page + 1 }) }}>
          {t("purchases.showMore", { shown: shown.disposals.length, count: shown.last.count })}
        </Button>
      )}
      {adding && <DisposalDialog inventory={inventory} currency={currency} onSaved={() => { setAdding(false); reload() }} onClose={() => setAdding(false)} />}
    </div>
  )
}
