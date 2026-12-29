import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { ArrowLeftIcon, PencilIcon, PlusIcon, Trash2Icon } from "lucide-react"

import { Button, buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { inventoryApi, type Article, type ArticleCategory, type Box } from "@/utils/api/inventory"
import { getCategoryLabel } from "@/utils/i18n-labels"

import { CHECKLIST_SETTINGS, loanErrorMessage, loansApi, type Checklist, type ChecklistKind, type LoanSettings } from "./api"
import ChecklistForm from "./ChecklistForm"
import { SETTINGS_PATH } from "./settings"

type Data = { settings: LoanSettings; lists: Checklist[]; categories: ArticleCategory[]; articles: Article[]; boxes: Box[] }

/** The checklists of the selected inventory. */
export default function ChecklistsPage() {
  const { selectedInventoryUuid } = useSelectedInventory()
  const { t } = useTranslation()
  return (
    <BaseScreen
      title={t("loans.checklists.title")}
      description={t("loans.checklists.description")}
      actions={<Link to="/app/loans" className={cn(buttonVariants({ variant: "outline" }))}><ArrowLeftIcon />{t("loans.title")}</Link>}
    >
      {selectedInventoryUuid && <InventoryChecklists key={selectedInventoryUuid} inventory={selectedInventoryUuid} />}
    </BaseScreen>
  )
}

function InventoryChecklists({ inventory }: { inventory: string }) {
  const { t, i18n } = useTranslation()
  // Null until the server answered.
  const [data, setData] = useState<Data | null>(null)
  const [editing, setEditing] = useState<{ kind: ChecklistKind; id: number | null } | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<{ reason: unknown; fallbackKey: string } | null>(null)

  useEffect(() => {
    let active = true
    Promise.all([
      loansApi.getSettings(inventory), loansApi.listChecklists(inventory), inventoryApi.listCategories(), inventoryApi.listArticles(), inventoryApi.listBoxes(),
    ])
      .then(([settings, lists, categories, articles, boxes]) => { if (active) setData({ settings, lists, categories, articles, boxes }) })
      .catch((reason: unknown) => { if (active) setError({ reason, fallbackKey: "loans.errors.checklistLoad" }) })
    return () => { active = false }
  }, [inventory])

  // The message is at the top, the button that caused it may be far down the list.
  const errorRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => { if (error) errorRef.current?.scrollIntoView({ block: "center" }) }, [error])

  async function run(action: () => Promise<(current: Data) => Partial<Data>>, fallbackKey: string) {
    setSaving(true)
    setError(null)
    try {
      const changed = await action()
      setData((current) => current && { ...current, ...changed(current) })
    } catch (reason) {
      setError({ reason, fallbackKey })
    } finally {
      setSaving(false)
    }
  }

  const nameOf = (list: Checklist) => list.entry_name ?? (list.category_name ? t("loans.checklists.place.ofCategory", { name: getCategoryLabel(list.category_name) }) : t("loans.checklists.place.inventory"))
  // The general lists first, like the order in which they are used together.
  const rank = (list: Checklist) => list.inventory ? 0 : list.category ? 1 : 2

  function remove(list: Checklist) {
    if (!window.confirm(t("loans.checklists.confirmDelete", { name: nameOf(list) }))) return
    void run(async () => {
      await loansApi.deleteChecklist(list.id)
      return ({ lists }) => ({ lists: lists.filter((other) => other.id !== list.id) })
    }, "loans.errors.checklistDelete")
  }

  const form = (kind: ChecklistKind, checklist: Checklist | null) => data && (
    <ChecklistForm
      key={checklist?.id ?? "new"} kind={kind} checklist={checklist} lists={data.lists} inventory={inventory}
      categories={data.categories} articles={data.articles} boxes={data.boxes} saving={saving}
      onCancel={() => setEditing(null)}
      onSave={(payload, place) => void run(async () => {
        const saved = await (checklist ? loansApi.updateChecklist(checklist.id, payload) : loansApi.createChecklist({ kind, ...place, ...payload }))
        setEditing(null)
        return ({ lists }) => ({ lists: [...lists.filter((other) => other.id !== saved.id), saved] })
      }, "loans.errors.checklistSave")}
    />
  )

  return (
    <div className="flex w-full flex-col gap-8">
      {error && <p ref={errorRef} className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{loanErrorMessage(t, i18n.language, error.reason, error.fallbackKey)}</p>}
      {data && (Object.keys(CHECKLIST_SETTINGS) as ChecklistKind[]).map((kind) => {
        const setting = CHECKLIST_SETTINGS[kind]
        const lists = data.lists.filter((list) => list.kind === kind).sort((a, b) => rank(a) - rank(b) || nameOf(a).localeCompare(nameOf(b), i18n.language))
        return (
          <section key={kind} className="flex flex-col gap-4">
            <div className="grid gap-2 text-sm">
              <div>
                <h2 className="text-lg font-semibold">{t(`loans.checklists.kinds.${kind}.title`)}</h2>
                <p className="text-muted-foreground">{t(`loans.checklists.kinds.${kind}.hint`)}</p>
              </div>
              {/* Whether they are asked is a setting of the inventory. */}
              <p className={data.settings[setting] ? "text-muted-foreground" : "rounded-lg border p-3"}>
                {t(data.settings[setting] ? "loans.checklists.switchedOn" : "loans.checklists.switchedOff")}{" "}
                <Link to={SETTINGS_PATH} className="text-primary hover:underline">{t("loans.settings.link")}</Link>
              </p>
            </div>
            {lists.map((list) => editing?.id === list.id ? form(kind, list) : (
              <div key={list.id} className="grid gap-3 rounded-xl border p-4">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <h3 className="min-w-0 font-medium break-words">{nameOf(list)}</h3>
                  <div className="flex flex-wrap gap-2">
                    <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => setEditing({ kind, id: list.id })}><PencilIcon />{t("loans.kits.edit")}</Button>
                    <Button type="button" variant="destructive" size="sm" disabled={saving} onClick={() => remove(list)}><Trash2Icon />{t("actions.delete")}</Button>
                  </div>
                </div>
                {list.items.length === 0 && !list.add_general && <p className="text-sm text-muted-foreground">{t("loans.checklists.noItems")}</p>}
                <ol className="grid list-inside list-decimal gap-1 text-sm break-words">
                  {list.items.map((item) => <li key={item.id}>{item.text}<span className="text-muted-foreground">{item.required && ` · ${t("loans.checklists.required")}`}{item.blocks_lending && ` · ${t("loans.checklists.blocks")}`}</span></li>)}
                </ol>
                {list.add_general && <p className="text-sm text-muted-foreground">{t("loans.checklists.addsGeneral")}</p>}
              </div>
            ))}
            {editing?.kind === kind && editing.id === null
              ? form(kind, null)
              : <div><Button type="button" variant="outline" disabled={saving} onClick={() => setEditing({ kind, id: null })}><PlusIcon />{t("loans.checklists.new")}</Button></div>}
          </section>
        )
      })}
    </div>
  )
}
