import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import { quantityName, type ItemLine, type MissingItem } from "./api"

type MissingItemsDialogProps = {
  missing: MissingItem[]
  // What can be booked without the missing items; not empty.
  rest: Pick<ItemLine, "entry_name" | "quantity">[]
  busy: boolean
  // It would only be asked for, not booked.
  asking?: boolean
  onBookRest: () => void
  onCancel: () => void
}

/** Some of the chosen items or kits aren't free, and nothing is booked yet: book the others, or cancel. */
export default function MissingItemsDialog({ missing, rest, busy, asking = false, onBookRest, onCancel }: MissingItemsDialogProps) {
  const { t, i18n } = useTranslation()
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onCancel() }}>
      <DialogContent showCloseButton={false} className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t("loans.missing.title")}</DialogTitle>
          <DialogDescription>{t(asking ? "loans.requests.askRest.description" : "loans.missing.description")}</DialogDescription>
        </DialogHeader>
        <ul className="grid gap-1 rounded-lg border p-3">
          {missing.map((item, index) => (
            <li key={index} className="break-words">
              <span className="font-medium">{item.name}</span>
              {item.available > 0 && <span className="text-muted-foreground"> ({t("loans.missing.some", { available: item.available })})</span>}
            </li>
          ))}
        </ul>
        <p className="break-words">{t(asking ? "loans.requests.askRest.rest" : "loans.missing.rest", { items: new Intl.ListFormat(i18n.language).format(rest.map(quantityName)) })}</p>
        <DialogFooter>
          <Button type="button" variant="outline" disabled={busy} onClick={onCancel}>{t("actions.cancel")}</Button>
          <Button type="button" disabled={busy} onClick={onBookRest}>{t(busy ? "loans.saving" : asking ? "loans.requests.askRest.submit" : "loans.missing.bookRest")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
