import { useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"

import { isFree, nameWithQuantity, type DecidableItem, type NotFree, type RequestTexts } from "./decisions"
import FreeHint from "./FreeHint"

type DecisionDialogProps = {
  // Who asks.
  name: string
  items: DecidableItem[]
  needsEverything: boolean
  accept: boolean
  texts: RequestTexts
  // Offers to hand it out right after accepting it.
  handOutLabel?: string
  // Sends the answer. Resolves to the chosen items that turned out not to be free: then nothing is booked yet.
  onDecide: (chosen: number[], answer: string, handOut: boolean) => Promise<NotFree[]>
  errorMessage: (reason: unknown) => string
  // Also after the request was answered.
  onClose: () => void
}

type Missing = { item: DecidableItem; available: number }[]

/** Accepts all or some items of a request to borrow something, or declines it, with an optional answer. */
export default function DecisionDialog({ name, items, needsEverything, accept, texts, handOutLabel, onDecide, errorMessage, onClose }: DecisionDialogProps) {
  const { t } = useTranslation()
  const [chosen, setChosen] = useState(() => items.filter(isFree).map((item) => item.id))
  const [answer, setAnswer] = useState("")
  const [missing, setMissing] = useState<Missing>([])
  const [handOut, setHandOut] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  // Whether the people who decide pick what to accept.
  const choosesItems = accept && items.length > 1 && !needsEverything

  function choose(id: number, checked: boolean) {
    // In the order of the request: the first ones get the last pieces.
    setChosen(items.map((item) => item.id).filter((other) => other === id ? checked : chosen.includes(other)))
  }

  async function decide(ids: number[], andHandOut: boolean) {
    setBusy(true)
    setError("")
    setMissing([])
    setChosen(ids)
    setHandOut(andHandOut)
    try {
      const refused = (await onDecide(ids, answer.trim(), andHandOut))
        .flatMap(({ index, available }) => items.filter((item) => item.id === ids[index]).map((item) => ({ item, available })))
      if (refused.length > 0) setMissing(refused)
      else onClose()
    } catch (reason) {
      setError(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  const hint = !accept ? "declineHint" : choosesItems ? "acceptHintItems" : items.length > 1 ? "acceptHintSeveral" : "acceptHint"
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      {missing.length > 0 ? (
        <MissingContent
          missing={missing}
          rest={items.filter((item) => chosen.includes(item.id) && !missing.some((found) => found.item.id === item.id))}
          needsEverything={needsEverything}
          texts={texts}
          busy={busy}
          onAcceptRest={(rest) => void decide(rest, handOut)}
          onCancel={onClose}
        />
      ) : (
        <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{t(accept ? "visitorRequests.acceptTitle" : "visitorRequests.declineTitle", { name })}</DialogTitle>
            <DialogDescription>{t(`${texts.prefix}.${hint}`)}</DialogDescription>
          </DialogHeader>
          {choosesItems && (
            <ul className="divide-y rounded-lg border text-sm" aria-label={t("visitorRequests.items")}>
              {items.map((item) => (
                <li key={item.id}>
                  <label className="flex min-h-11 items-center gap-3 px-3 py-2">
                    <input type="checkbox" className="size-5 shrink-0" checked={chosen.includes(item.id)} disabled={busy || !item.can_accept} onChange={(event) => choose(item.id, event.target.checked)} />
                    <span className="grid min-w-0 gap-0.5">
                      <span className="font-medium break-words">{nameWithQuantity(item)} {item.place}</span>
                      {item.days && <span className="text-muted-foreground">{item.days}</span>}
                      {!isFree(item) && <FreeHint item={item} texts={texts} />}
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          )}
          <label className="grid gap-1.5 text-sm">
            {t(texts.answerLabel)}
            <Textarea value={answer} maxLength={1000} placeholder={t(`${texts.prefix}.${accept ? "acceptPlaceholder" : "declinePlaceholder"}`)} onChange={(event) => setAnswer(event.target.value)} />
          </label>
          {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>{t("actions.cancel")}</Button>
            {accept && handOutLabel && (
              <Button type="button" variant="outline" className="h-auto min-h-8 whitespace-normal" disabled={busy || chosen.length === 0} onClick={() => void decide(chosen, true)}>{handOutLabel}</Button>
            )}
            <Button type="button" disabled={busy || (accept && chosen.length === 0)} onClick={() => void decide(chosen, false)}>{t(accept ? "visitorRequests.accept" : "visitorRequests.decline")}</Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  )
}

type MissingContentProps = {
  missing: Missing
  rest: DecidableItem[]
  needsEverything: boolean
  texts: RequestTexts
  busy: boolean
  onAcceptRest: (rest: number[]) => void
  onCancel: () => void
}

/** Some of the chosen items aren't free any more, and nothing is booked yet: accept the others, or cancel. */
function MissingContent({ missing, rest, needsEverything, texts, busy, onAcceptRest, onCancel }: MissingContentProps) {
  const { t, i18n } = useTranslation()
  const canAcceptRest = rest.length > 0 && !needsEverything
  const text = (key: string, values = {}) => t(`${texts.prefix}.missing.${key}`, values)
  return (
    <DialogContent showCloseButton={false} className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
      <DialogHeader>
        <DialogTitle>{text("title")}</DialogTitle>
        <DialogDescription>{text("description")}</DialogDescription>
      </DialogHeader>
      <ul className="grid gap-1 rounded-lg border p-3">
        {missing.map(({ item, available }) => (
          <li key={item.id} className="break-words">
            <span className="font-medium">{nameWithQuantity(item)}</span>
            {available > 0 && <span className="text-muted-foreground"> ({text("some", { available })})</span>}
            {item.place}
          </li>
        ))}
      </ul>
      {needsEverything
        ? <p>{text("needsEverything")}</p>
        : canAcceptRest && <p className="break-words">{text("rest", { items: new Intl.ListFormat(i18n.language).format(rest.map(nameWithQuantity)) })}</p>}
      <DialogFooter>
        <Button type="button" variant="outline" disabled={busy} onClick={onCancel}>{t("actions.cancel")}</Button>
        {canAcceptRest && (
          <Button type="button" disabled={busy} onClick={() => onAcceptRest(rest.map((item) => item.id))}>{text("acceptRest")}</Button>
        )}
      </DialogFooter>
    </DialogContent>
  )
}
