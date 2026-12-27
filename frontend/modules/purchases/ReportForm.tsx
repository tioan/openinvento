import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { DownloadIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { purchasesApi, purchasesErrorMessage, type ReportFile, type ReportOptions } from "./api"
import { today } from "./money"
import { errorClass, selectClass } from "./styles"
import { useReloading } from "./useReloading"

/** Chooses what the insurance report is about and downloads it. */
export default function ReportForm({ inventory }: { inventory: string }) {
  const { t, i18n } = useTranslation()
  const { data, error: loadError } = useReloading(() => purchasesApi.value(inventory), inventory)
  const [options, setOptions] = useState<ReportOptions>({ value: "purchase", area: "", lowest: "", photos: true, period: null, notes: false, recipients: false })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const change = (changes: Partial<ReportOptions>) => { setError(""); setOptions((current) => ({ ...current, ...changes })) }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    // The button that was used says which file it is.
    const { submitter } = event.nativeEvent as SubmitEvent
    setBusy(true)
    setError("")
    try {
      await purchasesApi.downloadReport(inventory, (submitter?.getAttribute("value") ?? "pdf") as ReportFile, i18n.resolvedLanguage ?? "en", options)
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.report.error"))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-4 text-sm">
      <Link to="/app/purchases" className="justify-self-start text-primary hover:underline">{t("purchases.backToList")}</Link>
      <h2 className="text-lg font-semibold">{t("purchases.report.title")}</h2>
      <p className="text-muted-foreground">{t("purchases.report.hint")}</p>
      {loadError !== null && <p role="alert" className={errorClass}>{purchasesErrorMessage(loadError, t, "purchases.value.loadError")}</p>}
      <form className="grid max-w-md min-w-0 gap-4 rounded-xl border bg-card p-4" onSubmit={handleSubmit}>
        <label className="grid min-w-0 gap-1.5 font-medium">
          {t("purchases.report.area")}
          <select className={selectClass} value={options.area} disabled={busy} onChange={(event) => change({ area: event.target.value })}>
            <option value="">{t("purchases.report.everything")}</option>
            {data?.areas.map(({ uuid, name }) => <option key={uuid} value={uuid}>{name}</option>)}
          </select>
        </label>
        <label className="grid min-w-0 gap-1.5 font-medium">
          {t("purchases.report.value")}
          <select className={selectClass} value={options.value} disabled={busy} onChange={(event) => change({ value: event.target.value as ReportOptions["value"] })}>
            <option value="purchase">{t("purchases.report.valuePurchase")}</option>
            <option value="replacement">{t("purchases.report.valueReplacement")}</option>
          </select>
        </label>
        <div className="grid gap-1.5">
          <label className="grid gap-1.5 font-medium">
            {t("purchases.report.lowest")}
            <Input type="number" min={0} max={99999999.99} step="0.01" value={options.lowest} disabled={busy} aria-describedby="report-lowest-hint" onChange={(event) => change({ lowest: event.target.value })} />
          </label>
          <p id="report-lowest-hint" className="text-muted-foreground">{t("purchases.report.lowestHint")}</p>
        </div>
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={options.photos} disabled={busy} onChange={(event) => change({ photos: event.target.checked })} />
          <span>
            {t("purchases.report.photos")}
            <span className="block text-muted-foreground">{t("purchases.report.photosHint")}</span>
          </span>
        </label>
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={options.period !== null} disabled={busy} onChange={(event) => change({ period: event.target.checked ? [`${today(inventory).slice(0, 4)}-01-01`, today(inventory)] : null })} />
          <span>
            {t("purchases.report.disposals")}
            <span className="block text-muted-foreground">{t("purchases.report.disposalsHint")}</span>
          </span>
        </label>
        {options.period && (
          <fieldset className="grid min-w-0 gap-3 border-l-2 pl-3" disabled={busy} aria-label={t("purchases.report.disposals")}>
            <div className="grid grid-cols-2 gap-3">
              <label className="grid min-w-0 gap-1.5 font-medium">
                {t("purchases.report.from")}
                <Input type="date" required max={options.period[1]} value={options.period[0]} onChange={(event) => change({ period: [event.target.value, options.period![1]] })} />
              </label>
              <label className="grid min-w-0 gap-1.5 font-medium">
                {t("purchases.report.to")}
                <Input type="date" required min={options.period[0]} value={options.period[1]} onChange={(event) => change({ period: [options.period![0], event.target.value] })} />
              </label>
            </div>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1" checked={options.notes} onChange={(event) => change({ notes: event.target.checked })} />
              {t("purchases.report.notes")}
            </label>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1" checked={options.recipients} onChange={(event) => change({ recipients: event.target.checked })} />
              {t("purchases.report.recipients")}
            </label>
          </fieldset>
        )}
        <p className="text-muted-foreground">{t("purchases.report.private")}</p>
        {error && <p role="alert" className={errorClass}>{error}</p>}
        {busy && <p role="status">{t("purchases.report.creating")}</p>}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" value="pdf" disabled={busy}><DownloadIcon />{t("purchases.report.pdf")}</Button>
          <Button type="submit" value="csv" variant="outline" disabled={busy}><DownloadIcon />{t("purchases.report.csv")}</Button>
          {options.period && <Button type="submit" value="disposals" variant="outline" disabled={busy}><DownloadIcon />{t("purchases.report.disposalsCsv")}</Button>}
        </div>
      </form>
    </div>
  )
}
