import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

import { purchasesApi, purchasesErrorMessage, type Access } from "./api"
import CurrencySelect from "./CurrencySelect"
import { errorClass } from "./styles"

/** The first member who sets purchases up becomes their owner. */
export default function SetUpForm({ inventory, onDone }: { inventory: string; onDone: (access: Access) => void }) {
  const { t } = useTranslation()
  const [currency, setCurrency] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError("")
    try {
      onDone(await purchasesApi.setUp(inventory, currency))
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
      setBusy(false)
    }
  }

  return (
    <form className="grid max-w-xl gap-4 rounded-xl border bg-card p-5 text-sm" onSubmit={handleSubmit}>
      <h2 className="text-base font-semibold">{t("purchases.setUp.title")}</h2>
      <p>{t("purchases.setUp.owner")}</p>
      <p className="text-muted-foreground">{t("purchases.privacy")}</p>
      <label className="grid max-w-sm gap-1.5 font-medium">
        {t("purchases.fields.currency")}
        <CurrencySelect value={currency} disabled={busy} onChange={setCurrency} />
        <span className="font-normal text-muted-foreground">{t("purchases.settings.currencyHint")}</span>
      </label>
      {error && <p role="alert" className={errorClass}>{error}</p>}
      <Button type="submit" className="justify-self-start" disabled={busy}>{busy ? t("purchases.saving") : t("purchases.setUp.confirm")}</Button>
    </form>
  )
}
