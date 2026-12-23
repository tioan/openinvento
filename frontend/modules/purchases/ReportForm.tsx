import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { DownloadIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

import { purchasesApi, purchasesErrorMessage, type ReportOptions } from "./api"
import { errorClass, selectClass } from "./styles"
import { useReloading } from "./useReloading"

/** Chooses what the insurance report is about and downloads it. */
export default function ReportForm({ inventory }: { inventory: string }) {
  const { t, i18n } = useTranslation()
  const { data, error: loadError } = useReloading(() => purchasesApi.value(inventory), inventory)
  const [options, setOptions] = useState<ReportOptions>({ value: "purchase", area: "", lowest: "", photos: true })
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
      await purchasesApi.downloadReport(inventory, submitter?.getAttribute("value") === "csv" ? "csv" : "pdf", i18n.resolvedLanguage ?? "en", options)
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
        <p className="text-muted-foreground">{t("purchases.report.private")}</p>
        {error && <p role="alert" className={errorClass}>{error}</p>}
        {busy && <p role="status">{t("purchases.report.creating")}</p>}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" value="pdf" disabled={busy}><DownloadIcon />{t("purchases.report.pdf")}</Button>
          <Button type="submit" value="csv" variant="outline" disabled={busy}><DownloadIcon />{t("purchases.report.csv")}</Button>
        </div>
      </form>
    </div>
  )
}
