import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { Avatar } from "@/components/avatar"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import type { SettingPageProps } from "@/slots/slot-manager"
import { inventoryApi } from "@/utils/api/inventory"

import { purchasesApi, purchasesErrorMessage, type Access, type MemberAccess, type PurchaseKind } from "./api"
import CurrencySelect from "./CurrencySelect"
import SetUpForm from "./SetUpForm"
import { errorClass, selectClass } from "./styles"
import { useAccess } from "./useAccess"

const KINDS: PurchaseKind[] = ["private", "commercial"]
const LEVELS: MemberAccess[] = ["none", "see", "record"]

/** Who may see and record purchases. Only the owner decides. */
export default function PurchaseSettingsPage({ inventoryUuid }: SettingPageProps) {
  return <InventorySettings key={inventoryUuid} inventory={inventoryUuid} />
}

function InventorySettings({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const { access, setAccess, error: loadError } = useAccess(inventory)
  const isAdmin = useCan("admin", inventory)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function run(action: () => Promise<Access>) {
    setBusy(true)
    setError("")
    try {
      setAccess(await action())
    } catch (err) {
      setError(purchasesErrorMessage(err, t, "purchases.errors.save"))
    }
    setBusy(false)
  }

  if (!access) {
    return loadError !== null
      ? <p role="alert" className={errorClass}>{purchasesErrorMessage(loadError, t, "purchases.errors.load")}</p>
      : <p className="text-sm text-muted-foreground">{t("purchases.loading")}</p>
  }
  if (!access.set_up) {
    return (
      <div className="grid gap-4 text-sm">
        {isAdmin ? <SetUpForm inventory={inventory} onDone={setAccess} /> : <p>{t("purchases.setUp.byAdmin")}</p>}
        <p className="text-muted-foreground">{t("purchases.limits")}</p>
      </div>
    )
  }

  const own = access.is_owner ? "owner" : access.can_record ? "record" : access.can_see ? "see" : "none"
  return (
    <div className="grid max-w-2xl gap-6 text-sm">
      <p>{t(`purchases.settings.own.${own}`)}</p>
      {error && <p role="alert" className={errorClass}>{error}</p>}
      {access.can_take_over && (
        <section className="grid gap-3 rounded-xl border bg-card p-4">
          <p>{t("purchases.settings.ownerGone")}</p>
          <Button type="button" className="justify-self-start" disabled={busy} onClick={() => void run(() => purchasesApi.takeOver(inventory))}>{t("purchases.settings.takeOver")}</Button>
        </section>
      )}
      {access.can_name_owner && (
        <NewOwner
          title={t("purchases.settings.nameOwner")} hint={t("purchases.settings.nameOwnerHint")} inventory={inventory} busy={busy}
          onChosen={(user) => void run(() => purchasesApi.transfer(inventory, user))}
        />
      )}
      {access.is_owner && <OwnerSettings access={access} busy={busy} run={run} />}
      <p className="text-muted-foreground">{t(access.kind === "commercial" ? "purchases.privacyCommercial" : "purchases.privacy")}</p>
      <p className="text-muted-foreground">{t("purchases.limits")}</p>
    </div>
  )
}

function OwnerSettings({ access, busy, run }: { access: Access; busy: boolean; run: (action: () => Promise<Access>) => Promise<void> }) {
  const { t } = useTranslation()
  const { inventory, members = [], all_members: everyone = "none", kind = "private" } = access
  const levels = LEVELS.map((level) => <option key={level} value={level}>{t(`purchases.settings.levels.${level}`)}</option>)

  function changeKind(next: PurchaseKind) {
    if (window.confirm(t(`purchases.settings.kindConfirm.${next}`))) void run(() => purchasesApi.changeSettings(inventory, { kind: next }))
  }

  return (
    <>
      <label className="grid max-w-sm gap-1.5 font-medium">
        {t("purchases.fields.currency")}
        <CurrencySelect value={access.currency ?? ""} disabled={busy} onChange={(currency) => void run(() => purchasesApi.changeSettings(inventory, { currency }))} />
        <span className="font-normal text-muted-foreground">{t("purchases.settings.currencyHint")}</span>
      </label>
      <label className="grid max-w-sm gap-1.5 font-medium">
        {t("purchases.settings.kind")}
        <select className={selectClass} value={kind} disabled={busy} onChange={(event) => changeKind(event.target.value as PurchaseKind)}>
          {KINDS.map((each) => <option key={each} value={each}>{t(`purchases.settings.kinds.${each}`)}</option>)}
        </select>
        <span className="font-normal text-muted-foreground">{t(`purchases.settings.kindHints.${kind}`)}</span>
      </label>
      <section className="grid gap-3" aria-labelledby="purchase-members">
        <h3 id="purchase-members" className="text-base font-semibold">{t("purchases.settings.members")}</h3>
        <p className="text-muted-foreground">{t("purchases.settings.membersHint")}</p>
        <ul className="divide-y rounded-xl border bg-card">
          <li className="grid items-center gap-2 p-3 sm:grid-cols-[1fr_14rem]">
            <label htmlFor="purchase-all" className="font-medium">{t("purchases.settings.allMembers")}</label>
            <select id="purchase-all" className={selectClass} value={everyone} disabled={busy} onChange={(event) => { const level = event.target.value as MemberAccess; void run(() => purchasesApi.changeSettings(inventory, { all_members: level })) }}>{levels}</select>
          </li>
          {members.map(({ uuid, name, image, access: level }) => (
            <li key={uuid} className="grid items-center gap-2 p-3 sm:grid-cols-[1fr_14rem]">
              <label htmlFor={`purchase-member-${uuid}`} className="min-w-0 break-words">
                <Avatar name={name} image={image} className="mr-1 align-middle" /> {name}
                {LEVELS.indexOf(everyone) > LEVELS.indexOf(level) && <span className="block text-muted-foreground">{t("purchases.settings.moreThroughAll")}</span>}
              </label>
              <select id={`purchase-member-${uuid}`} className={selectClass} value={level} disabled={busy} onChange={(event) => { const next = event.target.value as MemberAccess; void run(() => purchasesApi.changeSettings(inventory, { members: [{ user: uuid, access: next }] })) }}>{levels}</select>
            </li>
          ))}
        </ul>
      </section>
      {members.length > 0 && (
        <NewOwner
          title={t("purchases.settings.passOn")} hint={t("purchases.settings.passOnHint")} inventory={inventory} busy={busy}
          candidates={members} onChosen={(user) => void run(() => purchasesApi.transfer(inventory, user))}
        />
      )}
    </>
  )
}

type NewOwnerProps = {
  title: string
  hint: string
  inventory: string
  busy: boolean
  // Loaded from the inventory if they aren't known.
  candidates?: { uuid: string; name: string }[]
  onChosen: (user: string) => void
}

function NewOwner({ title, hint, inventory, busy, candidates, onChosen }: NewOwnerProps) {
  const { t } = useTranslation()
  const [loaded, setLoaded] = useState<{ uuid: string; name: string }[]>([])
  const [failed, setFailed] = useState(false)
  const [user, setUser] = useState("")
  const known = candidates !== undefined
  useEffect(() => {
    if (known) return
    let active = true
    inventoryApi.getMembership(inventory).then(({ members }) => {
      if (active) setLoaded(members.map(({ uuid, name, username }) => ({ uuid, name: name || username })))
    }).catch(() => {
      if (active) setFailed(true)
    })
    return () => { active = false }
  }, [inventory, known])
  const members = candidates ?? loaded
  const chosen = members.find(({ uuid }) => uuid === user)

  return (
    <section className="grid gap-3 rounded-xl border bg-card p-4">
      <h3 className="text-base font-semibold">{title}</h3>
      <p className="text-muted-foreground">{hint}</p>
      {failed && <p role="alert" className={errorClass}>{t("purchases.errors.members")}</p>}
      <div className="flex flex-wrap gap-2">
        <select className={`${selectClass} max-w-xs`} aria-label={t("purchases.settings.newOwner")} value={user} disabled={busy} onChange={(event) => setUser(event.target.value)}>
          <option value="">{t("purchases.settings.chooseMember")}</option>
          {members.map(({ uuid, name }) => <option key={uuid} value={uuid}>{name}</option>)}
        </select>
        <Button
          type="button" variant="outline" size="lg" disabled={busy || !chosen}
          onClick={() => { if (chosen && window.confirm(t("purchases.settings.newOwnerConfirm", { name: chosen.name }))) onChosen(chosen.uuid) }}
        >{t("purchases.settings.makeOwner")}</Button>
      </div>
    </section>
  )
}
