import { useEffect, useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate } from "react-router"
import { ArrowLeftIcon, HandCoinsIcon, PackageIcon, PencilIcon, PlusIcon, Trash2Icon } from "lucide-react"

import { NoteText } from "@/components/notes"
import { Button, buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { Input } from "@/components/ui/input"
import { useCan } from "@/hooks/use-can"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { inventoryApi, type Article, type Box } from "@/utils/api/inventory"

import { loanErrorMessage, loansApi, type Kit, type KitPayload } from "./api"
import KitForm from "./KitForm"
import { useChecklist } from "./use-checklist"

/** The kits of the selected inventory: create, change, delete and lend them out. */
export default function KitsPage() {
  const { selectedInventoryUuid } = useSelectedInventory()
  const { t } = useTranslation()
  return (
    <BaseScreen
      title={t("loans.kits.title")}
      description={t("loans.kits.description")}
      actions={<Link to="/app/loans" className={cn(buttonVariants({ variant: "outline" }))}><ArrowLeftIcon />{t("loans.title")}</Link>}
    >
      {selectedInventoryUuid && <InventoryKits key={selectedInventoryUuid} inventory={selectedInventoryUuid} />}
    </BaseScreen>
  )
}

function InventoryKits({ inventory }: { inventory: string }) {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const canBorrow = useCan("borrow", inventory)
  const canEdit = useCan("edit", inventory)
  // Without this, the note for visitors can only be read.
  const canPublish = useCan("publish", inventory)
  // Null until the server answered.
  const [kits, setKits] = useState<Kit[] | null>(null)
  const [articles, setArticles] = useState<Article[]>([])
  const [boxes, setBoxes] = useState<Box[]>([])
  const [editing, setEditing] = useState<number | "new" | null>(null)
  const [lending, setLending] = useState<number | null>(null)
  const [saving, setSaving] = useState(false)
  const { withChecklist, dialog } = useChecklist()
  const [error, setError] = useState<{ reason: unknown; fallbackKey: string } | null>(null)

  useEffect(() => {
    let active = true
    Promise.all([loansApi.listKits(inventory), inventoryApi.listArticles(), inventoryApi.listBoxes()])
      .then(([loadedKits, loadedArticles, loadedBoxes]) => {
        if (!active) return
        setKits(loadedKits)
        setArticles(loadedArticles)
        setBoxes(loadedBoxes)
      })
      .catch((reason: unknown) => { if (active) setError({ reason, fallbackKey: "loans.errors.kitLoad" }) })
    return () => { active = false }
  }, [inventory])

  // The message is at the top, the button that caused it may be far down the list.
  const errorRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => { if (error) errorRef.current?.scrollIntoView({ block: "center" }) }, [error])

  async function run(action: () => Promise<void>, fallbackKey: string) {
    setSaving(true)
    setError(null)
    try {
      await action()
    } catch (reason) {
      setError({ reason, fallbackKey })
    } finally {
      setSaving(false)
    }
  }

  const save = (kit: Kit | null, payload: KitPayload) => run(async () => {
    await (kit ? loansApi.updateKit(kit.id, payload) : loansApi.createKit(inventory, payload))
    setKits(await loansApi.listKits(inventory))
    setEditing(null)
  }, "loans.errors.kitSave")

  function remove(kit: Kit) {
    if (!window.confirm(t("loans.kits.confirmDelete", { name: kit.name }))) return
    void run(async () => {
      await loansApi.deleteKit(kit.id)
      setKits((current) => current?.filter((other) => other.id !== kit.id) ?? null)
    }, "loans.errors.kitDelete")
  }

  function lend(event: FormEvent<HTMLFormElement>, kit: Kit) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const dueAt = String(data.get("due_at") ?? "")
    void run(async () => {
      const payload = { due_at: dueAt ? new Date(dueAt).toISOString() : null, notes: String(data.get("notes") ?? "") }
      const loans = await withChecklist("lend", { kit: kit.id }, "loans.errors.kitLend", (checklist) => loansApi.lendKit(kit.id, { ...payload, checklist }))
      if (loans) navigate("/app/loans")
    }, "loans.errors.kitLend")
  }

  const form = (kit: Kit | null) => (
    <KitForm key={kit?.id ?? "new"} kit={kit} articles={articles} boxes={boxes} canPublish={canPublish} saving={saving} onSave={(payload) => void save(kit, payload)} onCancel={() => setEditing(null)} />
  )

  return (
    <div className="flex w-full flex-col gap-4">
      {error && <p ref={errorRef} className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{loanErrorMessage(t, i18n.language, error.reason, error.fallbackKey)}</p>}
      {kits && canEdit && (editing === "new" ? form(null) : (
        <div><Button type="button" onClick={() => { setEditing("new"); setLending(null) }}><PlusIcon />{t("loans.kits.new")}</Button></div>
      ))}
      {kits?.length === 0 && editing !== "new" && <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("loans.kits.empty")}</div>}
      {kits?.map((kit) => editing === kit.id ? form(kit) : (
        <section key={kit.id} className="grid gap-4 rounded-xl border p-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex min-w-0 items-center gap-3">
              <PackageIcon className="size-4 shrink-0 text-muted-foreground" />
              <div className="min-w-0">
                <h2 className="font-medium break-words">{kit.name}</h2>
                <p className="text-sm break-words text-muted-foreground">
                  {kit.items.length === 0
                    ? t("loans.errors.codes.kit_empty")
                    : kit.items.map((item) => item.quantity > 1 ? `${item.entry_name} × ${item.quantity}` : item.entry_name).join(", ")}
                </p>
                <NoteText kind="visitors" clamp className="text-sm text-muted-foreground" text={kit.public_note} />
                <NoteText kind="internal" clamp className="text-sm text-muted-foreground" text={kit.internal_note} />
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {canBorrow && <Button type="button" size="sm" aria-expanded={lending === kit.id} disabled={saving || kit.items.length === 0} onClick={() => setLending(lending === kit.id ? null : kit.id)}><HandCoinsIcon />{t("loans.kits.lend")}</Button>}
              {canEdit && <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => { setEditing(kit.id); setLending(null) }}><PencilIcon />{t("loans.kits.edit")}</Button>}
              {canEdit && <Button type="button" variant="destructive" size="sm" disabled={saving} onClick={() => remove(kit)}><Trash2Icon />{t("actions.delete")}</Button>}
            </div>
          </div>
          {lending === kit.id && (
            <form className="grid gap-4 border-t pt-4 sm:grid-cols-2" onSubmit={(event) => lend(event, kit)}>
              <label className="grid gap-1.5 text-sm">
                {t("loans.dueDate")}
                <Input type="date" name="due_at" />
              </label>
              <label className="grid gap-1.5 text-sm">
                {t("loans.notes")}
                <Input name="notes" />
              </label>
              <div className="sm:col-span-2"><Button type="submit" disabled={saving}>{t(saving ? "loans.saving" : "loans.kits.confirmLend")}</Button></div>
            </form>
          )}
        </section>
      ))}
      {dialog}
    </div>
  )
}
