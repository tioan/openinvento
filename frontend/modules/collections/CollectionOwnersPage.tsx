import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { GlobeIcon } from "lucide-react"

import { Avatar } from "@/components/avatar"
import { Button } from "@/components/ui/button"
import BaseScreen from "@/layouts/BaseScreen"

import { collectionErrorMessage, collectionsApi, type AdministeredCollection, type Collection, type CollectionAdministration } from "./api"

type Member = NonNullable<Collection["owner"]>

const displayName = (user: Member) => user.name || user.username

/** For instance administrators: who owns which collection, in all inventories, and a new owner for any of them. */
export default function CollectionOwnersPage() {
  const { t } = useTranslation()
  const [data, setData] = useState<CollectionAdministration | null>(null)
  // Translated when shown, so a language change doesn't load the list again.
  const [loadError, setLoadError] = useState<unknown>(null)
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let active = true
    collectionsApi.administration()
      .then((loaded) => { if (active) setData(loaded) })
      .catch((err: unknown) => { if (active) setLoadError(err) })
    return () => { active = false }
  }, [attempt])

  async function assign(collection: AdministeredCollection, member: Member) {
    if (!window.confirm(t("collections.owners.confirm", { user: displayName(member), name: collection.name }))) return false
    setBusy(true)
    setError("")
    try {
      const updated = await collectionsApi.assignOwner(collection.uuid, member.uuid)
      setData((current) => current && {
        ...current, collections: current.collections.map((item) => (item.uuid === updated.uuid ? updated : item)),
      })
      return true
    } catch (err) {
      setError(collectionErrorMessage(err, t, "collections.errors.assignOwner"))
      return false
    } finally {
      setBusy(false)
    }
  }

  const alertClass = "rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive"

  return (
    <BaseScreen title={t("collections.owners.title")} eyebrow={t("modules.collections.name")} description={t("collections.owners.description")}>
      <div className="flex w-full flex-col items-start gap-6">
        <Link to="/app/collections" className="text-sm text-primary underline-offset-4 hover:underline">{t("collections.back")}</Link>
        {error && <p className={alertClass} role="alert">{error}</p>}
        {data === null ? (loadError === null ? <p className="text-sm text-muted-foreground">{t("collections.loading")}</p> : (
          <>
            <p className={alertClass} role="alert">{collectionErrorMessage(loadError, t, "collections.errors.load")}</p>
            <Button type="button" variant="outline" onClick={() => { setLoadError(null); setAttempt((count) => count + 1) }}>{t("collections.retry")}</Button>
          </>
        )) : data.collections.length === 0 ? (
          <div className="w-full rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("collections.owners.empty")}</div>
        ) : (
          <ul className="w-full rounded-xl border">
            {data.collections.map((collection) => {
              const inventory = data.inventories.find((candidate) => candidate.uuid === collection.inventory)
              return (
                <OwnerRow
                  key={collection.uuid}
                  collection={collection}
                  inventoryName={inventory?.name ?? ""}
                  members={(inventory?.members ?? []).filter((member) => member.uuid !== collection.owner?.uuid)}
                  busy={busy}
                  onAssign={(member) => assign(collection, member)}
                />
              )
            })}
          </ul>
        )}
      </div>
    </BaseScreen>
  )
}

type OwnerRowProps = {
  collection: AdministeredCollection
  inventoryName: string
  // Who can become the owner.
  members: Member[]
  busy: boolean
  onAssign: (member: Member) => Promise<boolean>
}

function OwnerRow({ collection, inventoryName, members, busy, onAssign }: OwnerRowProps) {
  const { t } = useTranslation()
  const [picked, setPicked] = useState("")
  const selectId = `collection-new-owner-${collection.uuid}`

  async function assign() {
    const member = members.find((candidate) => candidate.uuid === picked)
    if (member && await onAssign(member)) setPicked("")
  }

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 border-b p-4 text-sm last:border-b-0">
      <div className="min-w-0 flex-1 basis-60">
        <p className="font-medium break-words">{collection.name}</p>
        <p className="break-words text-muted-foreground">{inventoryName}</p>
        <p className={collection.owner ? "text-muted-foreground" : "font-medium text-destructive"}>
          {collection.owner ? <><Avatar name={displayName(collection.owner)} image={collection.owner.image} className="size-5 align-middle" /> {t("collections.ownedBy", { name: displayName(collection.owner) })}</> : t("collections.owners.none")}
        </p>
        {collection.is_public && <p className="inline-flex items-center gap-1 text-xs text-muted-foreground"><GlobeIcon className="size-3.5" />{t("collections.public.badge")}</p>}
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <label htmlFor={selectId} className="sr-only">{t("collections.owners.newOwner", { name: collection.name })}</label>
        <select
          id={selectId}
          className="h-9 max-w-full min-w-0 rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-50"
          value={picked}
          disabled={busy || members.length === 0}
          onChange={(event) => setPicked(event.target.value)}
        >
          <option value="">{members.length ? t("collections.pickMember") : t("collections.noOtherMembers")}</option>
          {members.map((member) => <option key={member.uuid} value={member.uuid}>{displayName(member)}</option>)}
        </select>
        <Button type="button" variant="outline" disabled={busy || !picked} onClick={() => void assign()}>{t("collections.owners.assign")}</Button>
      </div>
    </li>
  )
}
