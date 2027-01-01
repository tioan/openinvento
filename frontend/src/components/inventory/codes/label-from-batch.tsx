import { useState } from "react"
import { Tag } from "lucide-react"
import { useTranslation } from "react-i18next"

import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { inventoryApi, type InventoryEntry } from "@/utils/api/inventory"
import { labelChange } from "@/utils/entry-changes"
import { labelErrorMessage } from "@/utils/label-assignment"
import { formatLabelCode } from "@/utils/label-code"

type LabelFields = Pick<InventoryEntry, "label_code" | "label_from_batch">

/** On the page of an entry whose label was printed in advance: takes the label off again, so that it is free. */
export function LabelFromBatch({ entry, onDetached }: {
  entry: Pick<InventoryEntry, "uuid" | "name" | "inventory"> & LabelFields
  onDetached: (change: LabelFields) => void
}) {
  const { t } = useTranslation()
  const { inventories } = useSelectedInventory()
  const canEdit = useCan("edit", entry.inventory)
  const [detaching, setDetaching] = useState(false)
  const [error, setError] = useState("")
  const labelCode = entry.label_code
  if (!canEdit || !labelCode || !entry.label_from_batch) return null
  const code = formatLabelCode(labelCode, inventories.find(({ uuid }) => uuid === entry.inventory)?.label_code_grouping)

  async function detach(of: string) {
    if (!await askConfirm({
      title: t("assignLabel.detachQuestion.title"),
      text: t("assignLabel.detachQuestion.text", { code, name: entry.name }),
      action: t("assignLabel.detach"),
    })) return
    setDetaching(true)
    setError("")
    try {
      await inventoryApi.unassignLabel(of, entry.uuid)
      onDetached({ label_code: null, label_from_batch: false })
      labelChange.announce(entry.uuid)
    } catch (reason) {
      setError(labelErrorMessage(t, reason, t("scanActions.errors.failed")))
    } finally {
      setDetaching(false)
    }
  }

  return (
    <section aria-label={t("assignLabel.card", { code })} data-label-from-batch={labelCode} className="flex flex-wrap items-center gap-3 rounded-xl border bg-muted/15 p-4 text-sm sm:p-5">
      <Tag className="size-4 shrink-0 text-primary" />
      <div className="min-w-40 flex-1">
        <p className="font-semibold">{t("assignLabel.card", { code })}</p>
        <p className="text-muted-foreground">{t("assignLabel.cardHint")}</p>
      </div>
      <Button type="button" variant="outline" disabled={detaching} onClick={() => void detach(labelCode)}>{t("assignLabel.detach")}</Button>
      {error && <p role="alert" className="basis-full text-destructive">{error}</p>}
    </section>
  )
}
