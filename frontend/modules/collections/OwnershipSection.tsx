import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { UserRoundCogIcon } from "lucide-react"

import { Avatar } from "@/components/avatar"
import TakeOverButton from "@/components/public-link/TakeOverButton"
import { Button, buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { getCurrentSession } from "@/utils/api/auth"
import { inventoryApi, type InventoryUser } from "@/utils/api/inventory"

import { collectionsApi, type CollectionDetail, type EditMode } from "./api"
import type { RunCollectionAction } from "./useCollection"

const selectClass = "h-9 rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-50"

type OwnershipSectionProps = {
  collection: CollectionDetail
  busy: boolean
  run: RunCollectionAction
}

/** Who owns a collection and who may edit it. The owner passes it on here; administrators of the instance find the owners page. */
export default function OwnershipSection({ collection, busy, run }: OwnershipSectionProps) {
  const { t } = useTranslation()
  const [members, setMembers] = useState<InventoryUser[]>([])
  const [newOwner, setNewOwner] = useState("")
  const isOwner = collection.permissions.is_owner
  const inventory = collection.inventory
  const ownerUuid = collection.owner?.uuid
  const ownerName = collection.owner ? (collection.owner.name || collection.owner.username) : null

  // Administrators of the instance give any collection a new owner, on a page for all inventories.
  const [isAdmin, setIsAdmin] = useState(false)
  useEffect(() => {
    let active = true
    getCurrentSession()
      .then((session) => { if (active) setIsAdmin(Boolean(session.user?.is_superuser)) })
      .catch(() => undefined)
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!isOwner) return
    let active = true
    inventoryApi.getMembership(inventory).then((membership) => {
      // The owner is the user here; the others are who it can be passed on to.
      if (active) setMembers(membership.members.filter((member) => member.uuid !== ownerUuid))
    }).catch(() => undefined)
    return () => { active = false }
  }, [inventory, isOwner, ownerUuid])

  async function changeMode(mode: EditMode) {
    // From here on every member can make names and photos public by adding entries.
    if (mode === "shared" && collection.is_public && !window.confirm(`${t("collections.public.sharedWarning")} ${collection.rule_tags.length ? `${t("collections.public.ruleShared")} ` : ""}${t("collections.public.modeConfirm")}`)) return
    await run(() => collectionsApi.update(collection.uuid, { edit_mode: mode }), "collections.errors.save")
  }

  async function transfer() {
    const member = members.find((candidate) => candidate.uuid === newOwner)
    if (!member) return
    const question = t("collections.transferConfirm", { name: member.name || member.username })
    if (!window.confirm([
      question,
      collection.is_public && t("collections.public.transferHint"),
      collection.open_request_count > 0 && t("collections.requests.transferHint"),
    ].filter(Boolean).join(" "))) return
    const done = await run(() => collectionsApi.transfer(collection.uuid, member.uuid), "collections.errors.transfer")
    if (done) setNewOwner("")
  }

  return (
    <section className="grid gap-4 rounded-xl border bg-muted/15 p-5 text-sm">
      <h2 className="font-semibold">{t("collections.ownership")}</h2>
      <p>{ownerName ? <><Avatar name={ownerName} image={collection.owner?.image} className="size-6 align-middle" /> {t("collections.ownedBy", { name: ownerName })}</> : t("collections.noOwner")}</p>
      <p className="text-muted-foreground">{collection.edit_mode === "shared" ? t("collections.modeSharedHint") : t("collections.modeOwnerHint")}</p>
      {collection.permissions.can_take_over && (
        <TakeOverButton
          hasPublicLink={collection.has_public_link}
          busy={busy}
          onTakeOver={(keepLink) => run(() => collectionsApi.takeOver(collection.uuid, keepLink), "collections.errors.takeOver")}
        />
      )}
      {isOwner && (
        <>
          <label className="grid gap-1.5">
            {t("collections.editMode")}
            <select className={selectClass} value={collection.edit_mode} disabled={busy} onChange={(event) => void changeMode(event.target.value as EditMode)}>
              <option value="shared">{t("collections.modeShared")}</option>
              <option value="owner">{t("collections.modeOwner")}</option>
            </select>
          </label>
          <div className="grid gap-1.5">
            <label htmlFor={`collection-owner-${collection.uuid}`}>{t("collections.transfer")}</label>
            <div className="flex flex-wrap gap-2">
              <select id={`collection-owner-${collection.uuid}`} className={selectClass} value={newOwner} disabled={busy || members.length === 0} onChange={(event) => setNewOwner(event.target.value)}>
                <option value="">{members.length ? t("collections.pickMember") : t("collections.noOtherMembers")}</option>
                {members.map((member) => <option key={member.uuid} value={member.uuid}>{member.name || member.username}</option>)}
              </select>
              <Button type="button" variant="outline" disabled={busy || !newOwner} onClick={() => void transfer()}>{t("collections.transferButton")}</Button>
            </div>
          </div>
        </>
      )}
      {isAdmin && (
        <Link to="/app/collections/owners" className={cn(buttonVariants({ variant: "outline" }), "justify-self-start")}><UserRoundCogIcon />{t("collections.owners.open")}</Link>
      )}
    </section>
  )
}
