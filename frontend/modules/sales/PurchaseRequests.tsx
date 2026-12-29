import { useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, MailIcon, Trash2Icon, XIcon } from "lucide-react"

import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { mailLink } from "@/components/visitor-requests/mail"

import { salesApi, type PurchaseRequest, type PurchaseRequestItem, type RequestState } from "./api"
import DecideDialog from "./DecideDialog"
import { canHold, itemName, itemPrice, requestState } from "./purchase-items"
import SellDialog from "./SellDialog"

type Props = {
  inventory: string
  requests: PurchaseRequest[]
  currency: string
  busy: boolean
  // What the members wrote down about the offer of an item, or "".
  internalNoteOf: (item: PurchaseRequestItem) => string
  // Do something and load everything again.
  run: (action: () => Promise<unknown>, fallbackKey: string) => void
}

const FINISHED: RequestState[] = ["sold", "released", "expired", "declined"]

/** Whether anything of the request can be held now, or all of it if the buyer needs everything. */
const canAccept = ({ items, needs_everything }: PurchaseRequest) => needs_everything ? items.every(canHold) : items.some(canHold)

/** The requests of buyers with their contact data, for the people who decide on them. */
export default function PurchaseRequests({ inventory, requests, currency, busy, internalNoteOf, run }: Props) {
  const { t, i18n } = useTranslation()
  const [decision, setDecision] = useState<{ request: PurchaseRequest; accept: boolean } | null>(null)
  const [selling, setSelling] = useState<PurchaseRequestItem | null>(null)

  const reload = () => run(async () => undefined, "sales.errors.requests")

  // Asked for, but nothing is left for sale. Each article and kit once.
  const soldOut = new Map<string, PurchaseRequestItem>()
  for (const item of requests.flatMap((request) => request.items)) {
    if (item.state === "open" && !item.for_sale && (item.entry ?? item.kit_id) !== null) soldOut.set(`${item.entry ?? item.kit_id}`, item)
  }

  async function declineRest({ entry, kit_id, entry_name }: PurchaseRequestItem) {
    if (!await askConfirm({
      title: t("sales.requests.declineRestQuestion.title"),
      text: t("sales.requests.declineRestQuestion.text", { name: entry_name }),
      action: t("sales.requests.declineRest"),
      destructive: true,
    })) return
    if (entry !== null) run(() => salesApi.declineItem(inventory, { entry }), "sales.errors.decide")
    else if (kit_id !== null) run(() => salesApi.declineItem(inventory, { kit_id }), "sales.errors.decide")
  }

  async function release({ hold, entry_name }: PurchaseRequestItem) {
    if (hold === null || !await askConfirm({
      title: t("sales.requests.releaseQuestion.title"),
      text: t("sales.requests.releaseQuestion.text", { name: entry_name }),
      action: t("sales.requests.release"),
      destructive: true,
    })) return
    run(() => salesApi.release(hold), "sales.errors.save")
  }

  async function remove(request: PurchaseRequest) {
    if (!await askConfirm({
      title: t("visitorRequests.removeQuestion.title"),
      text: t("visitorRequests.removeQuestion.text", { name: request.name }),
      action: t("visitorRequests.remove"),
      destructive: true,
    })) return
    run(() => salesApi.removeRequest(request.uuid), "sales.errors.removeRequest")
  }

  function replyLink({ items, name, email, answer }: PurchaseRequest) {
    const entry = items.length === 1 ? items[0].entry_name : t("visitorRequests.itemCount", { count: items.length })
    const outcome = (key: "accepted" | "declined", state: RequestState) => {
      const found = items.filter((item) => item.state === state)
      return found.length === 0 ? "" : [
        t(`sales.requests.mail.${key}`), ...found.map((item) => `- ${itemName(item)}, ${itemPrice(item, t, i18n.language)}`),
      ].join("\n")
    }
    return mailLink(email, t("visitorRequests.mail.subject", { entry }), [
      t("visitorRequests.mail.greeting", { name }), outcome("accepted", "held"), outcome("declined", "declined"), answer,
    ])
  }

  return (
    <section id="requests" className="grid scroll-mt-4 gap-3" aria-labelledby="sales-requests">
      <h2 id="sales-requests" className="text-base font-semibold">{t("sales.requests.title")}</h2>
      {[...soldOut].map(([key, item]) => (
        <div key={key} className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3">
          <p className="min-w-0 flex-1 basis-48 break-words">{t("sales.requests.soldOut", { name: item.entry_name })}</p>
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void declineRest(item)}>{t("sales.requests.declineRest")}</Button>
        </div>
      ))}
      {requests.length === 0 ? (
        <p className="rounded-xl border border-dashed p-8 text-center text-muted-foreground">{t("sales.requests.none")}</p>
      ) : (
        <ul className="divide-y rounded-xl border bg-card">
          {requests.map((request) => (
            <li key={request.uuid} className="grid gap-3 p-4">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <p className="text-base font-medium break-words">{request.name}</p>
                <p className={request.state === "open" ? "font-medium text-primary" : "text-muted-foreground"}>{t(`sales.requests.state.${requestState(request)}`)}</p>
              </div>
              <div className="grid gap-1 break-words">
                <p>{request.email}{request.contact && ` · ${request.contact}`}</p>
                {request.message && <p className="whitespace-pre-line text-muted-foreground">{request.message}</p>}
                {request.answer && <p className="whitespace-pre-line"><span className="text-muted-foreground">{t("visitorRequests.yourAnswer")}</span> {request.answer}</p>}
              </div>
              <ul className="divide-y rounded-lg border" aria-label={t("visitorRequests.items")}>
                {request.items.map((item) => (
                  <li key={item.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 p-3">
                    <div className="grid min-w-0 flex-1 basis-48 gap-0.5">
                      <p className="font-medium break-words">{itemName(item)}</p>
                      <p>{itemPrice(item, t, i18n.language)}</p>
                      <ItemState item={item} isAlone={request.items.length === 1} />
                    </div>
                    {item.state === "held" && (
                      <div className="flex gap-2">
                        <Button type="button" size="sm" variant="outline" disabled={busy} aria-label={t("sales.sellTitle", { name: item.entry_name })} onClick={() => setSelling(item)}>{t("sales.holdSold")}</Button>
                        <Button type="button" size="sm" variant="ghost" disabled={busy} aria-label={`${t("sales.requests.release")}: ${item.entry_name}`} onClick={() => void release(item)}>{t("sales.requests.release")}</Button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
              {request.needs_everything && <p className="font-medium">{t("visitorRequests.needsEverythingNote")}</p>}
              <div className="flex flex-wrap gap-2">
                {request.state === "open" && (
                  <>
                    <Button type="button" size="sm" disabled={busy || !canAccept(request)} onClick={() => setDecision({ request, accept: true })}><CheckIcon />{t("visitorRequests.accept")}</Button>
                    <Button type="button" variant="outline" size="sm" disabled={busy} onClick={() => setDecision({ request, accept: false })}><XIcon />{t("visitorRequests.decline")}</Button>
                  </>
                )}
                <Button variant="ghost" size="sm" nativeButton={false} render={<a href={replyLink(request)} title={t("visitorRequests.replyHint")} />}><MailIcon />{t("visitorRequests.reply")}</Button>
                {FINISHED.includes(request.state) && (
                  <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => void remove(request)}><Trash2Icon />{t("visitorRequests.remove")}</Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {/* Reloads also after an error: someone else may have answered, or the pieces are gone. */}
      {decision && <DecideDialog key={decision.request.uuid} {...decision} internalNoteOf={internalNoteOf} onFailed={reload} onDecided={() => { setDecision(null); reload() }} onClose={() => setDecision(null)} />}
      {selling && selling.hold !== null && (
        <SellHeldDialog item={selling} hold={selling.hold} currency={currency} internalNote={internalNoteOf(selling)} onSold={() => { setSelling(null); reload() }} onClose={() => setSelling(null)} />
      )}
    </section>
  )
}

/** What became of an item, or whether it can be held now. */
function ItemState({ item, isAlone }: { item: PurchaseRequestItem; isAlone: boolean }) {
  const { t, i18n } = useTranslation()
  if (item.state === "open") {
    if (item.available === null) return <p className="text-amber-700 dark:text-amber-400">{t("sales.requests.notOffered")}</p>
    return canHold(item)
      ? <p className="text-emerald-700 dark:text-emerald-400">{t("sales.requests.available")}</p>
      : <p className="text-amber-700 dark:text-amber-400">{t("sales.requests.notAvailable", { available: item.available })}</p>
  }
  if (item.state === "held" && item.held_at) {
    const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" }).format(new Date(item.held_at))
    return (
      <p className="text-muted-foreground">
        {t("sales.requests.heldSince", { date })}{item.sold_quantity > 0 && ` · ${t("sales.requests.soldPieces", { count: item.sold_quantity })}`}
      </p>
    )
  }
  return isAlone ? null : <p className="text-muted-foreground">{t(`sales.requests.state.${item.state}`)}</p>
}

type SellHeldDialogProps = { item: PurchaseRequestItem; hold: number; currency: string; internalNote: string; onSold: () => void; onClose: () => void }

/** Records the sale of what is held for the buyer, at the price they agreed on. */
function SellHeldDialog({ item, hold, currency, internalNote, onSold, onClose }: SellHeldDialogProps) {
  const held = item.held_quantity ?? 0
  return (
    <SellDialog
      target={`holds/${hold}`}
      group={item.kit_id === null ? "sales" : "sales.kits"} currency={currency} name={item.entry_name} internalNote={internalNote}
      offer={{ price: item.agreed_price, pieces_for_sale: held, held_pieces: held, unheld_pieces: 0, sellable_pieces: 0, holds: [] }}
      hold={{ id: hold, quantity: held, note: "", held_by: "", is_requested: true, created_at: item.held_at ?? "" }}
      onSold={onSold} onClose={onClose}
    />
  )
}
