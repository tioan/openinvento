import { useTranslation } from "react-i18next"
import { Trash2Icon, TriangleAlert } from "lucide-react"

import { Button } from "@/components/ui/button"

import { collectionsApi, type CollectionDetail, type LoanRequest } from "./api"
import type { RunCollectionAction } from "./useCollection"

type DangerSectionProps = {
  collection: CollectionDetail
  busy: boolean
  run: RunCollectionAction
  onDeleted: () => void
}

/** The owner deletes the collection here, in a block of its own like the danger zone of an inventory, at the text size of the blocks above it. */
export default function DangerSection({ collection, busy, run, onDeleted }: DangerSectionProps) {
  const { t } = useTranslation()

  async function remove() {
    let requests: LoanRequest[] = []
    const loaded = !collection.permissions.can_decide || await run(async () => { requests = await collectionsApi.requests(collection.uuid) }, "collections.errors.requests")
    if (!loaded) return
    const open = requests.filter((request) => request.state === "open").length
    const active = requests.filter((request) => request.state === "accepted" || request.state === "lent").length
    if (!window.confirm([
      t("collections.deleteConfirm", { name: collection.name }),
      open > 0 && t("collections.requests.deleteCollectionHint", { count: open }),
      active > 0 && t("collections.requests.deleteCollectionActiveHint", { count: active }),
    ].filter(Boolean).join(" "))) return
    const done = await run(() => collectionsApi.remove(collection.uuid), "collections.errors.delete")
    if (done) onDeleted()
  }

  return (
    <section className="rounded-xl border border-destructive/40 p-5 text-sm">
      <div className="flex flex-col items-start gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex min-w-0 flex-wrap items-center gap-3 lg:flex-nowrap">
          <TriangleAlert className="size-5 shrink-0 text-destructive" />
          <h2 className="shrink-0 font-semibold text-destructive">{t("collections.danger.title")}</h2>
          <p className="min-w-0 wrap-anywhere text-muted-foreground">{t("collections.danger.text")}</p>
        </div>
        <Button type="button" variant="destructive" disabled={busy} onClick={() => void remove()}>
          <Trash2Icon />{t("collections.delete")}
        </Button>
      </div>
    </section>
  )
}
