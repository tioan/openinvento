import { useEffect, useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate, useParams, useSearchParams } from "react-router"
import { EyeIcon, EyeOffIcon, ImageIcon, MessageSquareTextIcon, PencilIcon, SettingsIcon, XIcon } from "lucide-react"

import Choice from "@/components/choice"
import { EntrySelection } from "@/components/inventory/shared/EntrySelection"
import { TagSelector } from "@/components/inventory/categories/tag-selector"
import PublicPageActions from "@/components/public-link/PublicPageActions"
import { Button, buttonVariants } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { MarkdownContent } from "@/components/ui/markdown-content"
import { MarkdownEditor } from "@/components/ui/markdown-editor"
import { useAddressChoice } from "@/hooks/use-address-choice"
import { useCan } from "@/hooks/use-can"
import BaseScreen from "@/layouts/BaseScreen"
import { cn } from "@/lib/utils"
import type { Tag } from "@/utils/api/inventory"

import { collectionErrorMessage, collectionsApi, publicCollectionUrl, type Candidate, type Collection } from "./api"
import CollectionEntryRow from "./CollectionEntryRow"
import CollectionNotLoaded from "./CollectionNotLoaded"
import CollectionsBelow from "./CollectionsBelow"
import EntryPicker from "./EntryPicker"
import KitsSection from "./KitsSection"
import RequestsSection from "./RequestsSection"
import RowNoteDialog from "./RowNoteDialog"
import RuleSection from "./RuleSection"
import { descendantsOf, inTreeOrder, MAX_LEVELS, pathName } from "./tree"
import { useCollection } from "./useCollection"
import { useKitCandidates } from "./useKitCandidates"
import { useSelectedInventoryUuid } from "./useSelectedInventory"

/** The lists of the page, in the order of their buttons. The entries are the start and have no name in the address. */
const LISTS = ["entries", "kits", "collections"] as const
type CollectionList = (typeof LISTS)[number]
const LIST_TITLES: Record<CollectionList, string> = { entries: "collections.entries", kits: "collections.kits.title", collections: "collections.below.title" }

const selectClass = "h-9 rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-50"

export default function CollectionPage() {
  const { collectionId = "" } = useParams()
  // A new page per collection keeps one collection's drafts off the next.
  return <CollectionView key={collectionId} uuid={collectionId} />
}

function CollectionView({ uuid }: { uuid: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { collection, notFound, loadError, error, busy, run, show, reload: reloadCollection, retry, refresh } = useCollection(uuid)
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const [parent, setParent] = useState("")
  const [tags, setTags] = useState<Tag[]>([])
  const [ruleTags, setRuleTags] = useState<string[]>([])
  // All collections of the inventory, for the ones below this one and to choose the one above.
  const [collections, setCollections] = useState<Collection[]>([])
  const [collectionsKnown, setCollectionsKnown] = useState(false)
  const [collectionsError, setCollectionsError] = useState<unknown>(null)
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [picked, setPicked] = useState<Candidate | null>(null)
  // The uuid of the entry whose note for visitors is being changed.
  const [noted, setNoted] = useState<string | null>(null)
  const coverInput = useRef<HTMLInputElement>(null)

  // Translated when shown, so a language change doesn't load the candidates again.
  const [candidatesError, setCandidatesError] = useState<unknown>(null)
  const [candidatesAttempt, setCandidatesAttempt] = useState(0)

  // An action for selected entries has changed them.
  useEffect(() => {
    function reload() {
      reloadCollection()
      setCandidatesAttempt((count) => count + 1)
    }
    window.addEventListener("openinvento:inventory-moved", reload)
    return () => window.removeEventListener("openinvento:inventory-moved", reload)
  }, [reloadCollection])

  const selectedInventory = useSelectedInventoryUuid()
  const canEdit = collection?.permissions.can_edit ?? false
  const isOwner = collection?.permissions.is_owner ?? false
  const inventory = collection?.inventory
  const canPublish = useCan("publish", inventory)
  const kitsToAdd = useKitCandidates(uuid, canEdit)
  const [address] = useSearchParams()

  useEffect(() => {
    if (!inventory || !canEdit) return
    let active = true
    collectionsApi.candidates(inventory)
      .then((loaded) => { if (active) setCandidates(loaded) })
      .catch((err: unknown) => { if (active) setCandidatesError(err) })
    return () => { active = false }
  }, [inventory, canEdit, candidatesAttempt])

  useEffect(() => {
    if (!inventory || !canEdit) return
    let active = true
    // Without the tags, the rule just can't be changed.
    collectionsApi.tags(inventory).then((loaded) => { if (active) setTags(loaded) }).catch(() => undefined)
    return () => { active = false }
  }, [inventory, canEdit])

  // Loaded again with every change of this collection, which can move it or one below it.
  useEffect(() => {
    if (!inventory) return
    let active = true
    collectionsApi.list(inventory).then((loaded) => {
      if (!active) return
      setCollections(loaded)
      setCollectionsError(null)
    }).catch((err: unknown) => { if (active) setCollectionsError(err) }).finally(() => { if (active) setCollectionsKnown(true) })
    return () => { active = false }
  }, [inventory, collection])

  const collectionsBelow = collections.filter((child) => child.parent === uuid)
  const canCreateBelow = canEdit && collection !== null && collection.path.length + 1 < MAX_LEVELS
  const rows: Record<CollectionList, number> = { entries: collection?.entries.length ?? 0, kits: collection?.kits.length ?? 0, collections: collectionsBelow.length }
  // Kits only with kits in the collection or kits that can be added, collections only with some in it or the right to add one.
  const offered: Record<CollectionList, boolean> = {
    entries: true, kits: rows.kits > 0 || kitsToAdd.candidates.length > 0, collections: rows.collections > 0 || canCreateBelow,
  }
  // The kits to add and the other collections come in after the collection. Until then the list the address names
  // stays, so the way back from a collection below doesn't show the entries for a moment.
  const awaited: Record<CollectionList, boolean> = { entries: false, kits: !kitsToAdd.known, collections: !collectionsKnown }
  const lists = LISTS.filter((name) => offered[name] || (awaited[name] && address.get("view") === name))
  const [list, openList] = useAddressChoice("view", lists, "entries")

  if (!collection) return <CollectionNotLoaded notFound={notFound} loadError={loadError} onRetry={retry} />

  const current = collection
  const cover = collectionsApi.coverUrl(current)
  const settingsPath = `/app/collections/${current.uuid}/settings`
  // Every member gets the link while it works.
  const publicLink = current.is_public && current.public_token ? publicCollectionUrl(current.public_token) : null
  // An entry that shows because of a collection below or the rule can still be added to this one itself.
  const inCollection = new Set(current.entries.filter((entry) => !entry.from_collection && entry.manual).map((entry) => entry.uuid))
  const below = new Set([current.uuid, ...descendantsOf(collections, current.uuid).map((collection) => collection.uuid)])
  const possibleParents = inTreeOrder(collections).filter(({ collection: candidate }) =>
    candidate.uuid === current.parent || (candidate.permissions.can_edit && !below.has(candidate.uuid)))
  const freeCandidates = candidates.filter((candidate) => !inCollection.has(candidate.uuid))
  const notedEntry = current.entries.find((entry) => entry.uuid === noted)

  function startEditing() {
    setName(current.name)
    setDescription(current.description)
    setParent(current.parent ?? "")
    setRuleTags(current.rule_tags)
    setEditing(true)
  }

  async function saveDetails(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const added = ruleTags.some((tag) => !current.rule_tags.includes(tag))
    const ruleChanged = added || ruleTags.length !== current.rule_tags.length
    if (added && current.is_public && !window.confirm(t("collections.public.ruleConfirm"))) return
    const saved = await run(() => collectionsApi.update(current.uuid, {
      name: name.trim(),
      description: description.trim(),
      ...(parent === (current.parent ?? "") ? {} : { parent: parent || null }),
      ...(ruleChanged ? { rule_tags: ruleTags } : {}),
    }), "collections.errors.save")
    if (saved) setEditing(false)
  }

  async function takeOut(child: Collection) {
    await run(async () => {
      await collectionsApi.update(child.uuid, { parent: null })
      return collectionsApi.get(current.uuid)
    }, "collections.errors.save")
  }

  async function createBelow(childName: string) {
    let created: string | null = null
    const done = await run(async () => {
      created = (await collectionsApi.create({ inventory: current.inventory, name: childName, description: "", parent: current.uuid })).uuid
    }, "collections.errors.create")
    if (done && created) navigate(`/app/collections/${created}`)
  }

  async function addPicked() {
    if (!picked) return
    const added = await run(() => collectionsApi.addEntries(current.uuid, [picked.uuid]), "collections.errors.addEntry")
    if (added) setPicked(null)
  }

  async function removeEntry(entry: string) {
    await run(async () => {
      await collectionsApi.removeEntry(current.uuid, entry)
      return collectionsApi.get(current.uuid)
    }, "collections.errors.removeEntry")
  }

  async function uploadCover(file: File | undefined) {
    if (file) await run(() => collectionsApi.uploadCover(current.uuid, file), "collections.errors.cover")
    if (coverInput.current) coverInput.current.value = ""
  }

  const entryList = current.entries.length === 0 ? (
    <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collections.noEntries")}</div>
  ) : (
    <div className="overflow-hidden rounded-xl border">
      {current.entries.map((entry) => (
        <CollectionEntryRow key={entry.uuid} entry={entry} inventory={current.inventory}>
          {entry.from_collection ? (
            <Link to={`/app/collections/${entry.from_collection.uuid}`} className="max-w-[45%] shrink-0 truncate text-sm text-muted-foreground underline-offset-4 hover:underline">
              {t("collections.fromCollection", { name: entry.from_collection.name })}
            </Link>
          ) : (
            <span className="flex shrink-0">
              {isOwner && (
                <Button type="button" variant="ghost" size="icon" disabled={busy} title={t("collections.notes.titleFor", { name: entry.name })} aria-label={t("collections.notes.titleFor", { name: entry.name })} onClick={() => setNoted(entry.uuid)}>
                  <MessageSquareTextIcon />
                </Button>
              )}
              {isOwner && (canPublish || !entry.hidden) && (
                <Button
                  type="button" variant="ghost" size="icon" disabled={busy}
                  title={t(entry.hidden ? "collections.public.show" : "collections.public.hide", { name: entry.name })}
                  aria-label={t(entry.hidden ? "collections.public.show" : "collections.public.hide", { name: entry.name })}
                  onClick={() => void run(() => collectionsApi.setHidden(current.uuid, entry.uuid, !entry.hidden), "collections.errors.hide")}
                >
                  {entry.hidden ? <EyeOffIcon /> : <EyeIcon />}
                </Button>
              )}
              {canEdit && entry.manual && (
                <Button type="button" variant="ghost" size="icon" disabled={busy} aria-label={t("collections.removeEntry", { name: entry.name })} onClick={() => void removeEntry(entry.uuid)}>
                  <XIcon />
                </Button>
              )}
            </span>
          )}
        </CollectionEntryRow>
      ))}
    </div>
  )

  return (
    <BaseScreen
      title={current.name}
      eyebrow={t("modules.collections.name")}
      actions={editing ? undefined : (
        <div className="flex flex-wrap gap-2">
          {canEdit && <Button type="button" variant="outline" onClick={startEditing}><PencilIcon />{t("collections.edit")}</Button>}
          <Link to={settingsPath} className={cn(buttonVariants({ variant: "outline" }))}><SettingsIcon />{t("collections.toSettings")}</Link>
          {publicLink && <PublicPageActions link={publicLink} />}
        </div>
      )}
    >
      <div className="flex w-full flex-col gap-8">
        {current.path.length > 0 && (
          <nav aria-label={t("collections.partOf")} className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-sm text-muted-foreground">
            <span>{t("collections.partOf")}:</span>
            {current.path.map((above, index) => (
              <span key={above.uuid} className="inline-flex min-w-0 max-w-full items-center gap-1.5">
                {index > 0 && <span aria-hidden="true">›</span>}
                <Link to={`/app/collections/${above.uuid}`} className="truncate text-primary underline-offset-4 hover:underline">{above.name}</Link>
              </span>
            ))}
          </nav>
        )}

        {error && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{error}</p>}

        {cover && <img src={cover} alt="" className="max-h-72 w-full rounded-xl border object-cover" />}

        {editing ? (
          <form className="grid gap-4 rounded-xl border bg-card p-5" onSubmit={saveDetails}>
            <label className="grid gap-1.5 text-sm">
              {t("collections.name")}
              <Input value={name} maxLength={100} onChange={(event) => setName(event.target.value)} required />
            </label>
            <div className="grid gap-1.5 text-sm">
              <p>{t("collections.description")}</p>
              <MarkdownEditor label={t("collections.description")} rows={3} maxLength={750} value={description} onChange={setDescription} initiallyEditing />
            </div>
            {possibleParents.length > 0 && (
              <label className="grid min-w-0 gap-1.5 text-sm">
                {t("collections.partOf")}
                <select name="parent" className={`${selectClass} w-full min-w-0`} value={parent} onChange={(event) => setParent(event.target.value)}>
                  <option value="">{t("collections.partOfNone")}</option>
                  {possibleParents.map((node) => <option key={node.collection.uuid} value={node.collection.uuid}>{pathName(node)}</option>)}
                </select>
                <span className="text-muted-foreground">{t("collections.partOfHint")}</span>
              </label>
            )}
            {tags.length > 0 && (
              <div className="grid gap-1.5 text-sm">
                <TagSelector tags={tags} value={ruleTags} onChange={setRuleTags} label={t("collections.rule.label")} />
                <span className="text-muted-foreground">{t("collections.rule.hint")}</span>
              </div>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <input ref={coverInput} type="file" accept="image/png,image/jpeg" className="hidden" onChange={(event) => void uploadCover(event.target.files?.[0])} />
              <Button type="button" variant="outline" disabled={busy} onClick={() => coverInput.current?.click()}><ImageIcon />{cover ? t("collections.replaceCover") : t("collections.addCover")}</Button>
              {cover && <Button type="button" variant="outline" disabled={busy} onClick={() => void run(() => collectionsApi.removeCover(current.uuid), "collections.errors.cover")}><XIcon />{t("collections.removeCover")}</Button>}
            </div>
            <div className="flex gap-2">
              <Button type="submit" disabled={busy || !name.trim()}>{t("collections.save")}</Button>
              <Button type="button" variant="outline" onClick={() => setEditing(false)}>{t("collections.cancel")}</Button>
            </div>
          </form>
        ) : current.description && (
          <div className="max-w-3xl wrap-anywhere text-muted-foreground"><MarkdownContent source={current.description} /></div>
        )}

        {/* Before the lists, as on the sales page: a request waits for an answer. */}
        {current.permissions.can_decide && <RequestsSection collection={current} onDecided={refresh} />}

        {collectionsError !== null && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{collectionErrorMessage(collectionsError, t, "collections.errors.load")}</p>}

        <div className="flex flex-col gap-4">
          <Choice label={t("collections.lists.label")} options={lists} value={list} textOf={(name) => t(LIST_TITLES[name])} countOf={(name) => rows[name]} onChange={openList} />

          {list === "entries" && (
            <section className="flex flex-col gap-3" aria-labelledby="collection-entries">
              <h2 id="collection-entries" className="sr-only">{t("collections.entries")}</h2>
              {/* Where entries come from without being added. The form shows the rule itself. */}
              {!editing && <RuleSection collection={current} />}
              {canEdit && candidatesError !== null && (
                <div className="flex flex-wrap items-center gap-2">
                  <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{collectionErrorMessage(candidatesError, t, "collections.errors.candidates")}</p>
                  <Button type="button" variant="outline" onClick={() => { setCandidatesError(null); setCandidatesAttempt((count) => count + 1) }}>{t("collections.retry")}</Button>
                </div>
              )}
              {canEdit && candidatesError === null && (
                <div className="flex flex-wrap items-center gap-2">
                  <div className="min-w-64 flex-1"><EntryPicker candidates={freeCandidates} value={picked} onValueChange={setPicked} disabled={busy} /></div>
                  <Button type="button" disabled={busy || !picked} onClick={() => void addPicked()}>{t("collections.addEntry")}</Button>
                </div>
              )}
              {canEdit && current.is_public && <p className="text-sm text-muted-foreground">{t("collections.public.addHint")}</p>}
              {/* The actions work with the places, tags and fields of the open inventory. */}
              {current.inventory === selectedInventory ? <div><EntrySelection entries={current.entries} lead={canEdit ? "collections:remove" : undefined} deleteLast>{entryList}</EntrySelection></div> : entryList}
            </section>
          )}

          {list === "kits" && <KitsSection collection={current} candidates={kitsToAdd.candidates} busy={busy} run={run} show={show} />}

          {list === "collections" && (
            <CollectionsBelow collection={current} collections={collections} below={collectionsBelow} canCreate={canCreateBelow} busy={busy} onTakeOut={(child) => void takeOut(child)} onCreate={(childName) => void createBelow(childName)} />
          )}
        </div>
        {notedEntry && (
          <RowNoteDialog
            key={notedEntry.uuid} name={notedEntry.name} row={notedEntry} canPublish={canPublish}
            save={(changes) => collectionsApi.setEntryNote(current.uuid, notedEntry.uuid, changes)}
            onSaved={(updated) => { show(updated); setNoted(null) }} onClose={() => setNoted(null)}
          />
        )}
      </div>
    </BaseScreen>
  )
}
