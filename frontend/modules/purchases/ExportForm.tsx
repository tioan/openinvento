import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { DownloadIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { purchasesApi, purchasesErrorMessage } from "./api"
import { today } from "./money"
import { errorClass } from "./styles"

type Props = {
  inventory: string
  // Whether there can be cancelled purchases.
  withCancelled: boolean
}

/** Downloads the purchases as a table, or together with their receipts. */
export default function ExportForm({ inventory, withCancelled }: Props) {
  const { t } = useTranslation()
  const [period, setPeriod] = useState<[string, string] | null>(null)
  const [cancelled, setCancelled] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    // The button that was used says which file it is.
    const { submitter } = event.nativeEvent as SubmitEvent
    setBusy(true)
    setError("")
    try {
      await purchasesApi.downloadPurchases(inventory, submitter?.getAttribute("value") === "zip" ? "zip" : "csv", period, cancelled)
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.export.error"))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-4 text-sm">
      <Link to="/app/purchases" className="justify-self-start text-primary hover:underline">{t("purchases.backToList")}</Link>
      <h2 className="text-lg font-semibold">{t("purchases.export.title")}</h2>
      <p className="text-muted-foreground">{t("purchases.export.hint")}</p>
      <form className="grid max-w-md min-w-0 gap-4 rounded-xl border bg-card p-4" onSubmit={handleSubmit}>
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={period !== null} disabled={busy} onChange={(event) => setPeriod(event.target.checked ? [`${today(inventory).slice(0, 4)}-01-01`, today(inventory)] : null)} />
          <span>
            {t("purchases.export.period")}
            <span className="block text-muted-foreground">{t("purchases.export.periodHint")}</span>
          </span>
        </label>
        {period && (
          <fieldset className="grid min-w-0 grid-cols-2 gap-3 border-l-2 pl-3" disabled={busy} aria-label={t("purchases.export.period")}>
            <label className="grid min-w-0 gap-1.5 font-medium">
              {t("purchases.report.from")}
              <Input type="date" required max={period[1]} value={period[0]} onChange={(event) => setPeriod([event.target.value, period[1]])} />
            </label>
            <label className="grid min-w-0 gap-1.5 font-medium">
              {t("purchases.report.to")}
              <Input type="date" required min={period[0]} value={period[1]} onChange={(event) => setPeriod([period[0], event.target.value])} />
            </label>
          </fieldset>
        )}
        {withCancelled && (
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-1" checked={cancelled} disabled={busy} onChange={(event) => setCancelled(event.target.checked)} />
            <span>
              {t("purchases.export.cancelled")}
              <span className="block text-muted-foreground">{t("purchases.export.cancelledHint")}</span>
            </span>
          </label>
        )}
        <p className="text-muted-foreground">{t("purchases.export.private")}</p>
        {error && <p role="alert" className={errorClass}>{error}</p>}
        {busy && <p role="status">{t("purchases.export.creating")}</p>}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" value="csv" disabled={busy}><DownloadIcon />{t("purchases.export.csv")}</Button>
          <Button type="submit" value="zip" variant="outline" disabled={busy}><DownloadIcon />{t("purchases.export.zip")}</Button>
        </div>
      </form>
    </div>
  )
}
