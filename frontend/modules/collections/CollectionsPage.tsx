import { useEffect, useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate } from "react-router"
import { GlobeIcon, LibraryBigIcon, PlusIcon, SettingsIcon, UserRoundCogIcon } from "lucide-react"

import { Button, buttonVariants } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { MarkdownEditor } from "@/components/ui/markdown-editor"
import BaseScreen from "@/layouts/BaseScreen"
import { cn } from "@/lib/utils"
import { getCurrentSession } from "@/utils/api/auth"

import { collectionErrorMessage, collectionsApi, type Collection } from "./api"
import { inTreeOrder } from "./tree"
import { useCan } from "@/hooks/use-can"
import { useSelectedInventoryUuid } from "./useSelectedInventory"

/** The page that the inventory settings add for the settings from module.json. Only Admins can open it. */
const MODULE_SETTINGS_PATH = "/app/inventory-settings/module-collections"

/** The collections of the selected inventory, with a form to create one. */
export default function CollectionsPage() {
  const inventory = useSelectedInventoryUuid()
  // A new list per inventory, so one inventory's collections never show under another.
  return <CollectionsList key={inventory ?? ""} inventory={inventory} />
}

function CollectionsList({ inventory }: { inventory: string | null }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const canEdit = useCan("edit", inventory)
  const isInventoryAdmin = useCan("admin", inventory)
  const [collections, setCollections] = useState<Collection[]>([])
  const [loading, setLoading] = useState(Boolean(inventory))
  // Translated when shown, so a language change doesn't load the list again.
  const [loadError, setLoadError] = useState<unknown>(null)
  const [attempt, setAttempt] = useState(0)
  // A creation that ends after switching to another inventory must not navigate away from it.
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const [error, setError] = useState("")
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const [saving, setSaving] = useState(false)
  const [publicDefault, setPublicDefault] = useState(false)

  const [isAdmin, setIsAdmin] = useState(false)
  useEffect(() => {
    let active = true
    getCurrentSession()
      .then((session) => { if (active) setIsAdmin(Boolean(session.user?.is_superuser)) })
      .catch(() => undefined)
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!inventory) return
    let active = true
    collectionsApi.list(inventory).then((loaded) => {
      if (active) setCollections(loaded)
    }).catch((err: unknown) => {
      if (active) setLoadError(err)
    }).finally(() => {
      if (active) setLoading(false)
    })
    // Only for the hint below. Without it, the new collection still shows that it is public.
    if (canEdit) collectionsApi.startsPublic(inventory).then((isPublic) => { if (active) setPublicDefault(isPublic) }).catch(() => undefined)
    return () => { active = false }
  }, [inventory, canEdit, attempt])

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!inventory || !name.trim()) return
    setSaving(true)
    setError("")
    try {
      const created = await collectionsApi.create({ inventory, name: name.trim(), description: description.trim() })
      if (mounted.current) navigate(`/app/collections/${created.uuid}`)
    } catch (err) {
      if (!mounted.current) return
      setError(collectionErrorMessage(err, t, "collections.errors.create"))
      setSaving(false)
    }
  }

  return (
    <BaseScreen
      title={t("modules.collections.name")}
      description={t("collections.pageDescription")}
      actions={isInventoryAdmin || isAdmin ? (
        <div className="flex flex-wrap gap-2">
          {isInventoryAdmin && <Link to={MODULE_SETTINGS_PATH} className={cn(buttonVariants({ variant: "outline" }))}><SettingsIcon />{t("collections.toSettings")}</Link>}
          {isAdmin && <Button variant="outline" nativeButton={false} render={<Link to="/app/collections/owners" />}><UserRoundCogIcon />{t("collections.owners.open")}</Button>}
        </div>
      ) : undefined}
    >
      <div className="flex w-full flex-col gap-8">
        {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}

        <section className="flex flex-col gap-3">
          {loading ? <p className="text-sm text-muted-foreground">{t("collections.loading")}</p> : loadError !== null ? (
            <div className="flex flex-wrap items-center gap-2">
              <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{collectionErrorMessage(loadError, t, "collections.errors.load")}</p>
              <Button type="button" variant="outline" onClick={() => { setLoadError(null); setLoading(true); setAttempt((count) => count + 1) }}>{t("collections.retry")}</Button>
            </div>
          ) : collections.length === 0 ? (
            <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collections.empty")}</div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {inTreeOrder(collections).map(({ collection, above }) => {
                const cover = collectionsApi.coverUrl(collection)
                return (
                  <Link key={collection.uuid} to={`/app/collections/${collection.uuid}`} className="group overflow-hidden rounded-xl border bg-card transition-colors hover:border-primary/50">
                    {cover ? (
                      <img src={cover} alt="" className="aspect-[3/1] w-full object-cover" />
                    ) : (
                      <div className="flex aspect-[3/1] w-full items-center justify-center bg-muted/40"><LibraryBigIcon className="size-6 text-muted-foreground" /></div>
                    )}
                    <div className="grid gap-1 p-4">
                      <p className="truncate font-medium group-hover:text-primary">{collection.name}</p>
                      {above.length > 0 && <p className="truncate text-xs text-muted-foreground">{t("collections.partOf")}: {above.map((parent) => parent.name).join(" › ")}</p>}
                      {collection.description && <p className="line-clamp-2 text-sm text-muted-foreground">{collection.description}</p>}
                      <p className="flex items-center gap-2 text-xs text-muted-foreground">
                        {t("collections.entryCount", { count: collection.entry_count })}
                        {collection.is_public && <span className="inline-flex items-center gap-1"><GlobeIcon className="size-3.5" />{t("collections.public.badge")}</span>}
                        {collection.open_request_count > 0 && <span className="font-medium text-primary">{t("collections.requests.openCount", { count: collection.open_request_count })}</span>}
                      </p>
                    </div>
                  </Link>
                )
              })}
            </div>
          )}
        </section>

        {canEdit && (
          <section className="rounded-xl border bg-card p-5">
            <div className="mb-5 flex items-center gap-3">
              <PlusIcon className="size-5 shrink-0 text-primary" />
              <div>
                <h2 className="font-semibold">{t("collections.new")}</h2>
                <p className="text-sm text-muted-foreground">{t("collections.newHint")}</p>
                {publicDefault && <p className="mt-1 flex items-start gap-1.5 text-sm"><GlobeIcon className="mt-0.5 size-3.5 shrink-0" />{t("collections.newPublicHint")}</p>}
              </div>
            </div>
            <form className="grid gap-4" onSubmit={handleCreate}>
              <label className="grid gap-1.5 text-sm">
                {t("collections.name")}
                <Input value={name} maxLength={100} onChange={(event) => setName(event.target.value)} required />
              </label>
              <div className="grid gap-1.5 text-sm">
                <p>{t("collections.description")}</p>
                <MarkdownEditor label={t("collections.description")} rows={3} maxLength={750} value={description} onChange={setDescription} initiallyEditing />
              </div>
              <div>
                <Button type="submit" disabled={saving || !name.trim() || !inventory}>
                  {saving ? t("collections.saving") : t("collections.create")}
                </Button>
              </div>
            </form>
          </section>
        )}
      </div>
    </BaseScreen>
  )
}
