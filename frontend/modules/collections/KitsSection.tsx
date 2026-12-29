import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { EyeIcon, EyeOffIcon, MessageSquareTextIcon, PackageOpenIcon, XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"

import { collectionsApi, type CollectionDetail, type KitCandidate } from "./api"
import { kitContents } from "./request-items"
import RowNote from "./RowNote"
import RowNoteDialog from "./RowNoteDialog"

type KitsSectionProps = {
  collection: CollectionDetail
  busy: boolean
  run: (action: () => Promise<CollectionDetail | void>, fallbackKey: string) => Promise<boolean>
  // Takes the result of a change that reported its own errors.
  show: (collection: CollectionDetail) => void
}

/** The kits of a collection. Not there while its inventory has none, or the loans module is off. */
export default function KitsSection({ collection, busy, run, show }: KitsSectionProps) {
  const { t, i18n } = useTranslation()
  const [candidates, setCandidates] = useState<KitCandidate[]>([])
  const [picked, setPicked] = useState("")
  // The id of the kit whose note for visitors is being changed.
  const [noted, setNoted] = useState<number | null>(null)
  const { uuid, kits, permissions } = collection
  const canEdit = permissions.can_edit
  const canPublish = useCan("publish", collection.inventory)

  useEffect(() => {
    if (!canEdit) return
    let active = true
    // Without them the kits that are already here still show.
    collectionsApi.kitCandidates(uuid).then((loaded) => { if (active) setCandidates(loaded) }).catch(() => undefined)
    return () => { active = false }
  }, [uuid, canEdit])

  if (kits.length === 0 && (!canEdit || candidates.length === 0)) return null

  // A kit that shows because of a collection below can still be added to this one itself.
  const inCollection = new Set(kits.filter((kit) => !kit.from_collection).map((kit) => kit.id))
  const free = candidates.filter((kit) => !inCollection.has(kit.id))
  const notedKit = kits.find((kit) => kit.id === noted)

  async function add() {
    if (await run(() => collectionsApi.addKits(uuid, [Number(picked)]), "collections.errors.addKit")) setPicked("")
  }

  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">{t("collections.kits.title")}</h2>
      {canEdit && free.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <select
            className="h-9 min-w-64 flex-1 rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-50"
            aria-label={t("collections.kits.pick")} value={picked} disabled={busy} onChange={(event) => setPicked(event.target.value)}
          >
            <option value="">{t("collections.kits.pick")}</option>
            {free.map((kit) => <option key={kit.id} value={kit.id}>{kit.name}</option>)}
          </select>
          <Button type="button" disabled={busy || !picked} aria-label={t("collections.kits.add")} onClick={() => void add()}>{t("collections.addEntry")}</Button>
        </div>
      )}
      {canEdit && collection.is_public && <p className="text-sm text-muted-foreground">{t("collections.kits.publicHint")}</p>}
      {kits.length > 0 && (
        <ul className="overflow-hidden rounded-xl border">
          {kits.map((kit) => {
            const visibility = t(kit.hidden ? "collections.public.show" : "collections.public.hide", { name: kit.name })
            return (
              <li key={kit.id} className="border-b p-3 last:border-b-0">
                <div className="flex items-center justify-between gap-4">
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-muted/40"><PackageOpenIcon className="size-4 text-muted-foreground" /></span>
                    <div className="min-w-0">
                      <p className="font-medium break-words">{kit.name}</p>
                      <p className="text-sm break-words text-muted-foreground">{kitContents(i18n.language, kit.items)}</p>
                      {kit.hidden && <p className="text-xs text-muted-foreground">{t("collections.public.hidden")}</p>}
                    </div>
                  </div>
                  {kit.from_collection ? (
                    <Link to={`/app/collections/${kit.from_collection.uuid}`} className="max-w-[45%] shrink-0 truncate text-sm text-muted-foreground underline-offset-4 hover:underline">
                      {t("collections.fromCollection", { name: kit.from_collection.name })}
                    </Link>
                  ) : <span className="flex shrink-0">
                    {permissions.is_owner && (
                      <Button type="button" variant="ghost" size="icon" disabled={busy} title={t("collections.notes.titleFor", { name: kit.name })} aria-label={t("collections.notes.titleFor", { name: kit.name })} onClick={() => setNoted(kit.id)}>
                        <MessageSquareTextIcon />
                      </Button>
                    )}
                    {permissions.is_owner && (canPublish || !kit.hidden) && (
                      <Button type="button" variant="ghost" size="icon" disabled={busy} title={visibility} aria-label={visibility} onClick={() => void run(() => collectionsApi.setKitHidden(uuid, kit.id, !kit.hidden), "collections.errors.hide")}>
                        {kit.hidden ? <EyeOffIcon /> : <EyeIcon />}
                      </Button>
                    )}
                    {canEdit && (
                      <Button
                        type="button" variant="ghost" size="icon" disabled={busy} aria-label={t("collections.removeEntry", { name: kit.name })}
                        onClick={() => void run(async () => {
                          await collectionsApi.removeKit(uuid, kit.id)
                          return collectionsApi.get(uuid)
                        }, "collections.errors.removeEntry")}
                      >
                        <XIcon />
                      </Button>
                    )}
                  </span>}
                </div>
                <RowNote row={kit} className="mt-1.5" />
              </li>
            )
          })}
        </ul>
      )}
      {notedKit && (
        <RowNoteDialog
          key={notedKit.id} name={notedKit.name} row={notedKit} canPublish={canPublish}
          save={(changes) => collectionsApi.setKitNote(uuid, notedKit.id, changes)}
          onSaved={(updated) => { show(updated); setNoted(null) }} onClose={() => setNoted(null)}
        />
      )}
    </section>
  )
}
