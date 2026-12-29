import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

import { purchasesApi, purchasesErrorMessage, type ArticleValue, type EntryValue } from "./api"
import CurrencySelect from "./CurrencySelect"
import { dialogClass, errorClass } from "./styles"

type Props = {
  entry: string
  value: ArticleValue["replacement"]
  /** For a new value. */
  currency: string
  onSaved: (value: EntryValue) => void
  onClose: () => void
}

/** What buying one piece again would cost. It is only entered by hand. */
export default function ReplacementDialog({ entry, value, currency: usual, onSaved, onClose }: Props) {
  const { t } = useTranslation()
  const [amount, setAmount] = useState(value?.each ?? "")
  const [currency, setCurrency] = useState(value?.currency ?? usual)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function save(change: () => Promise<EntryValue>) {
    setBusy(true)
    setError("")
    try {
      onSaved(await change())
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
      setBusy(false)
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void save(() => purchasesApi.setReplacementValue(entry, { amount, currency }))
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }} disablePointerDismissal>
      <DialogContent className={`${dialogClass} sm:max-w-md`}>
        <form className="grid min-w-0 gap-4" onSubmit={handleSubmit} onChange={() => setError("")}>
          <DialogHeader>
            <DialogTitle>{t("purchases.value.replacement")}</DialogTitle>
            <DialogDescription>{t("purchases.value.replacementHint")}</DialogDescription>
          </DialogHeader>
          <label className="grid gap-1.5 font-medium">
            {t("purchases.value.forOnePiece")}
            <Input type="number" min={0} max={99999999.99} step="0.01" required value={amount} disabled={busy} onChange={(event) => setAmount(event.target.value)} />
          </label>
          <label className="grid gap-1.5 font-medium">
            {t("purchases.fields.currency")}
            <CurrencySelect value={currency} disabled={busy} onChange={setCurrency} />
          </label>
          {error && <p role="alert" className={errorClass}>{error}</p>}
          <DialogFooter>
            {value && <Button type="button" variant="outline" className="sm:mr-auto" disabled={busy} onClick={() => void save(() => purchasesApi.removeReplacementValue(entry))}>{t("purchases.line.remove")}</Button>}
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>{t("purchases.cancel")}</Button>
            <Button type="submit" disabled={busy}>{busy ? t("purchases.saving") : t("purchases.save")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
