import { useState, type ReactNode } from "react"
import { ArrowRight, FolderInput, Minus, PackagePlus, Plus, Undo2 } from "lucide-react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useCan } from "@/hooks/use-can"
import type { CodeLookupMatch } from "@/utils/api/inventory"
import { canMove, isPlace } from "@/utils/scan-actions"

type EntryActionsProps = {
  entry: CodeLookupMatch
  /** With stock tracking, taking and adding come first. Without it, moving does. */
  stockTracking: boolean
  busy: boolean
  /** back is the uuid of the scanned piece, if it is there again. */
  onStock: (change: number, back?: string[]) => void
  onMove: () => void
  onPutIn: () => void
  onOpen?: () => void
  /** The buttons of modules. */
  children?: ReactNode
}

/** The buttons for what can be done with a scanned entry, as far as the role in its inventory allows it. */
export function EntryActions({ entry, stockTracking, busy, onStock, onMove, onPutIn, onOpen, children }: EntryActionsProps) {
  const { t } = useTranslation()
  const canEdit = useCan("edit", entry.inventory.uuid)
  const canTake = useCan("take_stock", entry.inventory.uuid)
  const [amount, setAmount] = useState("1")
  const count = /^\d+$/.test(amount) ? Number(amount) : 0
  const gonePiece = entry.serial_number?.gone ? entry.serial_number.piece : null

  const stock = entry.type === "article" && (canEdit || (canTake && !gonePiece)) && (gonePiece ? (
    <Button key="stock" type="button" className="h-11" variant="outline" disabled={busy} onClick={() => onStock(1, [gonePiece])}>
      <Undo2 /> {t("articles.pieces.back")}
    </Button>
  ) : (
    <div key="stock" className="grid gap-2" role="group" aria-label={t("scanActions.stock")}>
      <div className="flex gap-2">
        <Button type="button" variant="outline" size="icon" className="size-11" aria-label={t("scanActions.less")} disabled={busy || count <= 1} onClick={() => setAmount(String(count - 1))}>
          <Minus />
        </Button>
        <Input
          name="amount"
          aria-label={t("scanActions.amount")}
          inputMode="numeric"
          autoComplete="off"
          maxLength={6}
          disabled={busy}
          className="h-11 min-w-0 flex-1 text-center"
          value={amount}
          onChange={(event) => setAmount(event.target.value.trim())}
        />
        <Button type="button" variant="outline" size="icon" className="size-11" aria-label={t("scanActions.more")} disabled={busy} onClick={() => setAmount(String(count + 1))}>
          <Plus />
        </Button>
      </div>
      <div className="grid auto-cols-fr grid-flow-col gap-2">
        {canTake && <Button type="button" className="h-11" variant={stockTracking ? "default" : "outline"} disabled={busy || count < 1} onClick={() => onStock(-count)}>
          {t("scanActions.take")}
        </Button>}
        {canEdit && <Button type="button" className="h-11" variant="outline" disabled={busy || count < 1} onClick={() => onStock(count)}>
          {t("scanActions.add")}
        </Button>}
      </div>
    </div>
  ))
  const move = canEdit && canMove(entry) && (
    <Button key="move" type="button" className="h-11" variant={entry.type === "article" && !stockTracking ? "default" : "outline"} disabled={busy} onClick={onMove}>
      <FolderInput /> {t("scanActions.move")}
    </Button>
  )

  return (
    <div className="grid gap-3">
      {stockTracking ? [stock, move] : [move, stock]}
      {children}
      {canEdit && isPlace(entry) && (
        <Button type="button" className="h-11" variant="outline" disabled={busy} onClick={onPutIn}>
          <PackagePlus /> {t("scanActions.putIn")}
        </Button>
      )}
      {onOpen && (
        <Button type="button" className="h-11" variant="ghost" disabled={busy} onClick={onOpen}>
          {t("scanActions.open")} <ArrowRight />
        </Button>
      )}
    </div>
  )
}
