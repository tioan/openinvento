import { useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { PlusIcon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { contactInput } from "@/components/visitor-requests/contact"
import ContactFields from "@/components/visitor-requests/ContactFields"
import { confirmDiscard } from "@/components/visitor-requests/discard"
import RequestSent from "@/components/visitor-requests/RequestSent"
import SwitchField from "@/components/visitor-requests/SwitchField"

import { publicPurchaseUrl, refusedItems, salesApi, salesErrorMessage, type PublicRequestInfo } from "./api"
import { formatMoney, priceLabel } from "./prices"
import { MAX_ITEMS, withoutItem, type DraftLine, type PurchaseDraft } from "./purchase-draft"
import { listNames } from "./purchase-items"
import { purchaseRequestStore } from "./purchase-request-store"

type PurchaseRequestDialogProps = {
  // Of the sales page's public link.
  token: string
  currency: string
  info: PublicRequestInfo
  // With at least one line.
  draft: PurchaseDraft
  canChooseMore: boolean
  onChange: (draft: PurchaseDraft) => void
  // Back to the page; the draft stays.
  onChooseMore: () => void
  // Drops the draft.
  onClose: () => void
}

const isFree = ({ item }: DraftLine) => item.price !== null && Number(item.price) === 0

/** A visitor asks to buy one or more articles or kits, and then gets the private link to the answer. */
export default function PurchaseRequestDialog({ token, currency, info, draft, canChooseMore, onChange, onChooseMore, onClose }: PurchaseRequestDialogProps) {
  const { t, i18n } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  // Of the request, once it is sent.
  const [requestToken, setRequestToken] = useState<string | null>(null)

  const { lines } = draft
  const isSingle = lines.length === 1
  const total = lines.reduce((sum, line) => sum + Number(line.quantity) * Number(line.amount || line.item.price || 0), 0)

  const update = (change: Partial<PurchaseDraft>) => onChange({ ...draft, ...change })
  const updateLine = (id: string, change: Partial<DraftLine>) =>
    update({ lines: lines.map((line) => line.item.id === id ? { ...line, ...change } : line) })

  async function close() {
    if (await confirmDiscard(t, draft)) onClose()
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const contact = contactInput(event.currentTarget, draft)
    setBusy(true)
    setError("")
    try {
      const created = await salesApi.askToBuy(token, {
        items: lines.map(({ item, quantity, amount }) => ({
          ...("items" in item ? { kit: item.id } : { offer: item.id }), quantity: Number(quantity), amount: amount || null,
        })),
        needs_everything: draft.needsEverything && !isSingle,
        ...contact,
      })
      setRequestToken(created.token)
    } catch (err) {
      const refused = refusedItems(err)
      // Each item has its own number of pieces that are left, so only the first one is named then.
      const available = refused[0]?.available
      const named = available === undefined ? refused : refused.slice(0, 1)
      const names = named.flatMap(({ index }) => lines[index]?.item.name ?? [])
      const message = available === undefined
        ? salesErrorMessage(err, t, "sales.errors.request")
        : t("sales.errors.sales_not_enough_pieces", { available })
      setError(names.length > 0 && !isSingle ? t("sales.requests.refused", { items: listNames(i18n.language, names), reason: message }) : message)
    } finally {
      setBusy(false)
    }
  }

  return (
    // A click next to the dialog must not throw away the form. The link is shown only once, so only "Done" closes it,
    // and nothing does while it is on its way.
    <Dialog open disablePointerDismissal onOpenChange={(open) => { if (!open && !requestToken && !busy) void close() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto" showCloseButton={false}>
        {requestToken ? (
          <RequestSent link={publicPurchaseUrl(requestToken)} token={requestToken} store={purchaseRequestStore} onClose={onClose} />
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>{isSingle ? t("sales.requests.askFor", { name: lines[0].item.name }) : t("sales.requests.askForSeveral", { count: lines.length })}</DialogTitle>
              <DialogDescription>{t("sales.requests.formHint")}</DialogDescription>
            </DialogHeader>
            <form className="grid gap-4 text-sm" onSubmit={submit}>
              {isSingle ? (
                <LineFields line={lines[0]} currency={currency} onChange={(change) => updateLine(lines[0].item.id, change)} />
              ) : (
                <ul className="divide-y rounded-lg border" aria-label={t("visitorRequests.items")}>
                  {lines.map((line) => (
                    <li key={line.item.id} className="grid gap-2 p-3">
                      <div className="flex items-center gap-2">
                        <span className="min-w-0 flex-1 font-medium break-words">{line.item.name}</span>
                        <Button type="button" variant="ghost" size="icon" disabled={busy} aria-label={t("visitorRequests.removeItem", { name: line.item.name })} onClick={() => onChange(withoutItem(draft, line.item.id))}>
                          <XIcon />
                        </Button>
                      </div>
                      <LineFields named line={line} currency={currency} onChange={(change) => updateLine(line.item.id, change)} />
                    </li>
                  ))}
                </ul>
              )}
              {canChooseMore && lines.length < MAX_ITEMS && (
                <Button type="button" variant="outline" className="justify-self-start" disabled={busy} onClick={onChooseMore}><PlusIcon />{t("sales.requests.chooseMore")}</Button>
              )}
              {total > 0 && <p className="font-medium">{t("sales.requests.total", { total: formatMoney(total, currency, i18n.language) })}</p>}
              {!isSingle && (
                <SwitchField checked={draft.needsEverything} onChange={(needsEverything) => update({ needsEverything })} label={t("visitorRequests.needsEverything")}>
                  {t("visitorRequests.needsEverythingHint")}
                </SwitchField>
              )}
              <ContactFields value={draft} onChange={update} />
              <p className="text-muted-foreground">
                {t(info.members_decide ? "sales.requests.privacyMembers" : "sales.requests.privacyOwner")}{" "}
                {t("sales.requests.privacyRetention", { count: info.retention_days })}
              </p>
              {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive" role="alert">{error}</p>}
              <DialogFooter>
                <Button type="button" variant="outline" disabled={busy} onClick={() => void close()}>{t("sales.cancel")}</Button>
                <Button type="submit" disabled={busy}>{t("visitorRequests.send")}</Button>
              </DialogFooter>
            </form>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

type LineFieldsProps = {
  line: DraftLine
  currency: string
  // Whether the labels have to say which item they are for.
  named?: boolean
  onChange: (change: Partial<DraftLine>) => void
}

/** How many of an article or kit, and for how much. Something to give away has no amount. */
function LineFields({ line, currency, named = false, onChange }: LineFieldsProps) {
  const { t, i18n } = useTranslation()
  const { item, quantity, amount } = line
  const hint = item.price === null ? "" : t(item.negotiable ? "sales.requests.amountEmpty" : "sales.requests.amountFixed")
  return (
    <>
      <p className="text-muted-foreground">{priceLabel(item, currency, t, i18n.language)}</p>
      {(item.pieces > 1 || !isFree(line)) && (
        <div className="grid gap-3 min-[360px]:grid-cols-2">
          {item.pieces > 1 && (
            <label className="grid min-w-0 content-end gap-1.5">
              {t("sales.requests.quantity")}
              <Input
                type="number" required min={1} max={item.pieces} step={1} value={quantity} aria-label={named ? t("sales.requests.quantityOf", { name: item.name }) : undefined}
                onChange={(event) => onChange({ quantity: event.target.value })}
              />
            </label>
          )}
          {!isFree(line) && (
            <label className="grid min-w-0 content-end gap-1.5">
              {t(item.pieces > 1 ? "sales.requests.amountEach" : "sales.requests.amount", { currency })}
              <Input
                type="number" required={item.price === null} min={0} max={99999999.99} step="0.01" value={amount} placeholder={item.price ?? undefined}
                aria-label={named ? t("sales.requests.amountOf", { name: item.name }) : undefined} onChange={(event) => onChange({ amount: event.target.value })}
              />
            </label>
          )}
        </div>
      )}
      {hint && !isFree(line) && <p className="text-muted-foreground">{hint}</p>}
    </>
  )
}
