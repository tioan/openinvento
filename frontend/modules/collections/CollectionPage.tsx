import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate, useParams } from "react-router"
import { ArchiveIcon, BoxIcon, EyeIcon, EyeOffIcon, ImageIcon, PencilIcon, Trash2Icon, XIcon } from "lucide-react"

import { Avatar } from "@/components/avatar"
import CardPhoto from "@/components/card-photo"
import { TagSelector } from "@/components/inventory/tag-selector"
import TakeOverButton from "@/components/public-link/TakeOverButton"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { useCan } from "@/hooks/use-can"
import BaseScreen from "@/layouts/BaseScreen"
import { ApiError, getSmallPhotoUrl } from "@/utils/api/base"
import { inventoryApi, type InventoryUser, type Tag } from "@/utils/api/inventory"

import { collectionErrorMessage, collectionsApi, type Candidate, type Collection, type CollectionDetail, type EditMode, type LoanRequest } from "./api"
import CollectionsBelow from "./CollectionsBelow"
import EntryPicker from "./EntryPicker"
import KitsSection from "./KitsSection"
import PublicViewSection from "./PublicViewSection"
import RequestsSection from "./RequestsSection"
import RuleSection from "./RuleSection"
import { descendantsOf, inTreeOrder, pathName } from "./tree"

const selectClass = "h-9 rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-50"

export default function CollectionPage() {
  const { collectionId = "" } = useParams()
  // A new page per collection keeps one collection's drafts off the next.
  return <CollectionView key={collectionId} uuid={collectionId} />
}

function CollectionView({ uuid }: { uuid: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [collection, setCollection] = useState<CollectionDetail | null>(null)
  const [notFound, setNotFound] = useState(false)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const [parent, setParent] = useState("")
  const [tags, setTags] = useState<Tag[]>([])
  const [ruleTags, setRuleTags] = useState<string[]>([])
  // All collections of the inventory, for the ones below this one and to choose the one above.
  const [collections, setCollections] = useState<Collection[]>([])
  const [collectionsError, setCollectionsError] = useState<unknown>(null)
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [picked, setPicked] = useState<Candidate | null>(null)
  const [members, setMembers] = useState<InventoryUser[]>([])
  const [newOwner, setNewOwner] = useState("")
  const coverInput = useRef<HTMLInputElement>(null)

  // Translated when shown, so a language change doesn't load the collection again.
  const [loadError, setLoadError] = useState<unknown>(null)
  const [attempt, setAttempt] = useState(0)
  const [candidatesError, setCandidatesError] = useState<unknown>(null)
  const [candidatesAttempt, setCandidatesAttempt] = useState(0)

  useEffect(() => {
    let active = true
    collectionsApi.get(uuid).then((loaded) => {
      if (active) setCollection(loaded)
    }).catch((err: unknown) => {
      if (!active) return
      if (err instanceof ApiError && err.status === 404) setNotFound(true)
      else setLoadError(err)
    })
    return () => { active = false }
  }, [uuid, attempt])

  const canEdit = collection?.permissions.can_edit ?? false
  const isOwner = collection?.permissions.is_owner ?? false
  const inventory = collection?.inventory
  const canPublish = useCan("publish", inventory)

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
    }).catch((err: unknown) => { if (active) setCollectionsError(err) })
    return () => { active = false }
  }, [inventory, collection])

  const ownerUuid = collection?.owner?.uuid

  useEffect(() => {
    if (!inventory || !isOwner) return
    let active = true
    inventoryApi.getMembership(inventory).then((membership) => {
      // The owner is the user here; the others are who it can be passed on to.
      if (active) setMembers(membership.members.filter((member) => member.uuid !== ownerUuid))
    }).catch(() => undefined)
    return () => { active = false }
  }, [inventory, isOwner, ownerUuid])

  const changes = useRef(0)

  const run = useCallback(async (action: () => Promise<CollectionDetail | void>, fallbackKey: string) => {
    changes.current += 1
    setBusy(true)
    setError("")
    try {
      const updated = await action()
      if (updated) setCollection(updated)
      return true
    } catch (err) {
      setError(collectionErrorMessage(err, t, fallbackKey))
      return false
    } finally {
      setBusy(false)
    }
  }, [t])

  /** Loads the collection again after a decision on a request, unless a newer change brings its own result. */
  async function refresh() {
    const before = changes.current
    try {
      const loaded = await collectionsApi.get(uuid)
      if (changes.current === before) setCollection(loaded)
    } catch {
      // The page still shows the state before; only the number of open requests is old.
    }
  }

  if (notFound) {
    return (
      <BaseScreen title={t("collections.notFound")}>
        <Link to="/app/collections" className="text-sm text-primary underline-offset-4 hover:underline">{t("collections.back")}</Link>
      </BaseScreen>
    )
  }
  if (!collection) {
    if (loadError === null) return <p className="text-sm text-muted-foreground">{t("collections.loading")}</p>
    return (
      <div className="flex flex-col items-start gap-3">
        <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{collectionErrorMessage(loadError, t, "collections.errors.loadOne")}</p>
        <Button type="button" variant="outline" onClick={() => { setLoadError(null); setAttempt((count) => count + 1) }}>{t("collections.retry")}</Button>
      </div>
    )
  }

  const current = collection
  const cover = collectionsApi.coverUrl(current)
  // An entry that shows because of a collection below or the rule can still be added to this one itself.
  const inCollection = new Set(current.entries.filter((entry) => !entry.from_collection && entry.manual).map((entry) => entry.uuid))
  const below = new Set([current.uuid, ...descendantsOf(collections, current.uuid).map((collection) => collection.uuid)])
  const possibleParents = inTreeOrder(collections).filter(({ collection: candidate }) =>
    candidate.uuid === current.parent || (candidate.permissions.can_edit && !below.has(candidate.uuid)))
  const freeCandidates = candidates.filter((candidate) => !inCollection.has(candidate.uuid))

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

  async function changeMode(mode: EditMode) {
    // From here on every member can make names and photos public by adding entries.
    if (mode === "shared" && current.is_public && !window.confirm(`${t("collections.public.sharedWarning")} ${current.rule_tags.length ? `${t("collections.public.ruleShared")} ` : ""}${t("collections.public.modeConfirm")}`)) return
    await run(() => collectionsApi.update(current.uuid, { edit_mode: mode }), "collections.errors.save")
  }

  async function transfer() {
    const member = members.find((candidate) => candidate.uuid === newOwner)
    if (!member) return
    const question = t("collections.transferConfirm", { name: member.name || member.username })
    if (!window.confirm([
      question,
      current.is_public && t("collections.public.transferHint"),
      current.open_request_count > 0 && t("collections.requests.transferHint"),
    ].filter(Boolean).join(" "))) return
    const done = await run(() => collectionsApi.transfer(current.uuid, member.uuid), "collections.errors.transfer")
    if (done) setNewOwner("")
  }

  async function remove() {
    let requests: LoanRequest[] = []
    const loaded = !current.permissions.can_decide || await run(async () => { requests = await collectionsApi.requests(current.uuid) }, "collections.errors.requests")
    if (!loaded) return
    const open = requests.filter((request) => request.state === "open").length
    const active = requests.filter((request) => request.state === "accepted" || request.state === "lent").length
    if (!window.confirm([
      t("collections.deleteConfirm", { name: current.name }),
      open > 0 && t("collections.requests.deleteCollectionHint", { count: open }),
      active > 0 && t("collections.requests.deleteCollectionActiveHint", { count: active }),
    ].filter(Boolean).join(" "))) return
    const done = await run(() => collectionsApi.remove(current.uuid), "collections.errors.delete")
    if (done) navigate("/app/collections")
  }

  const ownerName = current.owner ? (current.owner.name || current.owner.username) : null

  return (
    <BaseScreen
      title={current.name}
      eyebrow={t("modules.collections.name")}
      actions={canEdit && !editing ? (
        <Button type="button" variant="outline" onClick={startEditing}><PencilIcon />{t("collections.edit")}</Button>
      ) : undefined}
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
            <label className="grid gap-1.5 text-sm">
              {t("collections.description")}
              <Textarea value={description} maxLength={750} onChange={(event) => setDescription(event.target.value)} />
            </label>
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
              <Button type="button" variant="ghost" onClick={() => setEditing(false)}>{t("collections.cancel")}</Button>
            </div>
          </form>
        ) : current.description && (
          <p className="whitespace-pre-line text-muted-foreground">{current.description}</p>
        )}

        {!editing && <RuleSection collection={current} />}

        {collectionsError !== null && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{collectionErrorMessage(collectionsError, t, "collections.errors.load")}</p>}
        <CollectionsBelow collection={current} collections={collections} busy={busy} onTakeOut={(child) => void takeOut(child)} onCreate={(childName) => void createBelow(childName)} />

        <section className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold">{t("collections.entries")}</h2>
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
          {current.entries.length === 0 ? (
            <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collections.noEntries")}</div>
          ) : (
            <div className="overflow-hidden rounded-xl border">
              {current.entries.map((entry) => (
                <div key={entry.uuid} className="flex items-center justify-between gap-4 border-b p-3 last:border-b-0">
                  <Link to={entry.type === "box" ? `/app/boxes/${entry.uuid}` : `/app/articles/${entry.uuid}`} className="flex min-w-0 items-center gap-3 hover:text-primary">
                    {entry.image ? (
                      <CardPhoto src={getSmallPhotoUrl(entry.image) ?? ""} className="size-10 shrink-0 rounded-md object-cover" />
                    ) : (
                      <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-muted/40">
                        {entry.type === "box" ? <BoxIcon className="size-4 text-muted-foreground" /> : <ArchiveIcon className="size-4 text-muted-foreground" />}
                      </span>
                    )}
                    <span className="min-w-0">
                      <span className="block truncate font-medium">{entry.name}</span>
                      <span className="block truncate text-sm text-muted-foreground">{entry.location.length ? entry.location.join(" › ") : t("collections.noLocation")}</span>
                      {entry.through_tags.length > 0 && <span className="block truncate text-xs text-muted-foreground">{t("collections.rule.through", { tags: entry.through_tags.join(", ") })}</span>}
                      {entry.hidden && <span className="block text-xs text-muted-foreground">{t("collections.public.hidden")}</span>}
                    </span>
                  </Link>
                  {entry.from_collection ? (
                    <Link to={`/app/collections/${entry.from_collection.uuid}`} className="max-w-[45%] shrink-0 truncate text-sm text-muted-foreground underline-offset-4 hover:underline">
                      {t("collections.fromCollection", { name: entry.from_collection.name })}
                    </Link>
                  ) : (
                    <span className="flex shrink-0">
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
                </div>
              ))}
            </div>
          )}
        </section>

        <KitsSection collection={current} busy={busy} run={run} />

        {current.permissions.can_decide && <RequestsSection collection={current} onDecided={refresh} />}

        <PublicViewSection collection={current} collections={collections} busy={busy} run={run} />

        <section className="grid gap-4 rounded-xl border bg-muted/15 p-5 text-sm">
          <h2 className="font-semibold">{t("collections.ownership")}</h2>
          <p>{ownerName ? <><Avatar name={ownerName} image={current.owner?.image} className="size-6 align-middle" /> {t("collections.ownedBy", { name: ownerName })}</> : t("collections.noOwner")}</p>
          <p className="text-muted-foreground">{current.edit_mode === "shared" ? t("collections.modeSharedHint") : t("collections.modeOwnerHint")}</p>
          {current.permissions.can_take_over && (
            <TakeOverButton
              hasPublicLink={current.has_public_link}
              busy={busy}
              onTakeOver={(keepLink) => run(() => collectionsApi.takeOver(current.uuid, keepLink), "collections.errors.takeOver")}
            />
          )}
          {isOwner && (
            <>
              <label className="grid gap-1.5">
                {t("collections.editMode")}
                <select className={selectClass} value={current.edit_mode} disabled={busy} onChange={(event) => void changeMode(event.target.value as EditMode)}>
                  <option value="shared">{t("collections.modeShared")}</option>
                  <option value="owner">{t("collections.modeOwner")}</option>
                </select>
              </label>
              <div className="grid gap-1.5">
                <label htmlFor={`collection-owner-${current.uuid}`}>{t("collections.transfer")}</label>
                <div className="flex flex-wrap gap-2">
                  <select id={`collection-owner-${current.uuid}`} className={selectClass} value={newOwner} disabled={busy || members.length === 0} onChange={(event) => setNewOwner(event.target.value)}>
                    <option value="">{members.length ? t("collections.pickMember") : t("collections.noOtherMembers")}</option>
                    {members.map((member) => <option key={member.uuid} value={member.uuid}>{member.name || member.username}</option>)}
                  </select>
                  <Button type="button" variant="outline" disabled={busy || !newOwner} onClick={() => void transfer()}>{t("collections.transferButton")}</Button>
                </div>
              </div>
              <Button type="button" variant="destructive" className="justify-self-start" disabled={busy} onClick={() => void remove()}>
                <Trash2Icon />{t("collections.delete")}
              </Button>
            </>
          )}
        </section>
      </div>
    </BaseScreen>
  )
}
