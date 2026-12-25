import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { DownloadIcon, ExternalLinkIcon, Trash2Icon } from "lucide-react"

import { Button } from "@/components/ui/button"

import { isCommercial, purchasesApi, purchasesErrorMessage, type Purchase } from "./api"
import ReceiptInput from "./ReceiptInput"
import { hasReceipt, noReceipt, saveReceipts } from "./receipts"
import { errorClass } from "./styles"

type Props = { purchase: Purchase; canRecord: boolean; onChanged: () => Promise<void> }

/** The receipts of a purchase: download, open, add and delete, or mark as replaced if it is commercial. */
export default function ReceiptSection({ purchase, canRecord, onChanged }: Props) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState(noReceipt)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function run(action: () => Promise<unknown>, fallbackKey: string) {
    setBusy(true)
    setError("")
    try {
      await action()
    } catch (err) {
      setError(purchasesErrorMessage(err, t, fallbackKey))
    }
    setBusy(false)
  }

  function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => {
      const { left, error: failed } = await saveReceipts(purchase.uuid, draft)
      setDraft(left)
      await onChanged()
      if (failed !== null) throw failed
    }, "purchases.errors.receipt")
  }

  function remove(receipt: string) {
    if (!window.confirm(t("purchases.receipts.deleteConfirm"))) return
    void run(async () => {
      await purchasesApi.deleteReceipt(receipt)
      await onChanged()
    }, "purchases.errors.save")
  }

  function mark(receipt: string, replaced: boolean) {
    void run(async () => {
      await purchasesApi.markReceipt(receipt, replaced)
      await onChanged()
    }, "purchases.errors.save")
  }

  return (
    <section className="grid gap-3" aria-labelledby="purchase-receipts">
      <h3 id="purchase-receipts" className="text-base font-semibold">{t("purchases.receipts.title")}</h3>
      {purchase.receipts.length === 0 ? <p className="text-muted-foreground">{t("purchases.receipts.none")}</p> : (
        <ul className="divide-y rounded-xl border bg-card">
          {purchase.receipts.map((receipt, index) => {
            const name = t("purchases.receipts.number", { number: index + 1 })
            return (
              <li key={receipt.uuid} className="flex flex-wrap items-center gap-2 p-3">
                {receipt.link
                  ? <a href={receipt.link} target="_blank" rel="noopener noreferrer" className="flex min-w-0 flex-1 items-center gap-2 text-primary hover:underline"><ExternalLinkIcon className="size-4 shrink-0" /><span className="truncate">{receipt.link}</span></a>
                  : <Button type="button" variant="link" className="h-auto justify-start px-0" disabled={busy} onClick={() => void run(() => purchasesApi.downloadReceipt(receipt.uuid), "purchases.errors.download")}><DownloadIcon />{t("purchases.receipts.download", { name })}</Button>}
                {receipt.replaced && <span className="text-muted-foreground">{t("purchases.receipts.replaced")}</span>}
                {canRecord && isCommercial(purchase) && (
                  <Button
                    type="button" variant="ghost" size="sm" className="ml-auto" disabled={busy}
                    aria-label={t(receipt.replaced ? "purchases.receipts.restoreName" : "purchases.receipts.replaceName", { name })}
                    onClick={() => mark(receipt.uuid, !receipt.replaced)}
                  >{t(receipt.replaced ? "purchases.receipts.restore" : "purchases.receipts.replace")}</Button>
                )}
                {canRecord && !isCommercial(purchase) && <Button type="button" variant="ghost" size="icon" className="ml-auto" disabled={busy} aria-label={t("purchases.receipts.delete", { name })} onClick={() => remove(receipt.uuid)}><Trash2Icon /></Button>}
              </li>
            )
          })}
        </ul>
      )}
      {canRecord && (
        <form className="grid gap-3" onSubmit={add}>
          <ReceiptInput value={draft} disabled={busy} onChange={setDraft} />
          <Button type="submit" variant="outline" className="justify-self-start" disabled={busy || !hasReceipt(draft)}>{busy ? t("purchases.saving") : t("purchases.receipts.add")}</Button>
        </form>
      )}
      {error && <p role="alert" className={errorClass}>{error}</p>}
    </section>
  )
}
