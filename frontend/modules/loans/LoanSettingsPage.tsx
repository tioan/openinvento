import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"
import { ListChecksIcon } from "lucide-react"

import { buttonVariants } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { cn } from "@/lib/utils"
import type { SettingPageProps } from "@/slots/slot-manager"

import { CHECKLIST_SETTINGS, loansApi, REMINDER_DAYS, type ChecklistKind, type LoanSettings } from "./api"

/** The part of the inventory settings for loans: the rules, and whether the checklists are asked. */
export default function LoanSettingsPage({ inventoryUuid }: SettingPageProps) {
  // Nothing loaded for one inventory shows up under another.
  return <InventorySettings key={inventoryUuid} inventory={inventoryUuid} />
}

function InventorySettings({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const [settings, setSettings] = useState<LoanSettings | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveFailed, setSaveFailed] = useState(false)

  useEffect(() => {
    let active = true
    loansApi.getSettings(inventory)
      .then((loaded) => { if (active) setSettings(loaded) })
      .catch(() => { if (active) setLoadFailed(true) })
    return () => { active = false }
  }, [inventory])

  async function save(change: Partial<LoanSettings>) {
    setSaving(true)
    setSaveFailed(false)
    try {
      setSettings(await loansApi.updateSettings(inventory, change))
    } catch {
      setSaveFailed(true)
    } finally {
      setSaving(false)
    }
  }

  if (!settings) {
    return loadFailed
      ? <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">{t("loans.errors.settingsLoad")}</p>
      : <p className="text-sm text-muted-foreground">{t("settings.inventory.loading")}</p>
  }

  const reminders = REMINDER_DAYS.map((days) => ({
    value: String(days),
    label: days === 0 ? t("loans.settings.remindersOff") : t("loans.settings.reminderDays", { count: days }),
  }))

  return (
    <div className="flex w-full flex-col gap-8 text-sm">
      {saveFailed && <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-destructive">{t("loans.errors.settings")}</p>}

      <section className="grid gap-3" aria-labelledby="loans-settings-rules">
        <h3 id="loans-settings-rules" className="text-base font-semibold">{t("loans.settings.rules")}</h3>
        <div className="divide-y rounded-xl border">
          <SwitchRow id="loans-show-names" label={t("loans.settings.showNames")} hint={t("loans.settings.showNamesHint")} checked={settings.show_names} disabled={saving} onChange={(checked) => void save({ show_names: checked })} />
          <SwitchRow id="loans-ask-on-return" label={t("loans.settings.askOnReturn")} hint={t("loans.settings.askOnReturnHint")} checked={settings.ask_on_return} disabled={saving} onChange={(checked) => void save({ ask_on_return: checked })} />
          <SwitchRow id="loans-only-own-returns" label={t("loans.settings.onlyOwnReturns")} hint={t("loans.settings.onlyOwnReturnsHint")} checked={settings.only_own_returns} disabled={saving} onChange={(checked) => void save({ only_own_returns: checked })} />
          <SwitchRow id="loans-members-can-ask" label={t("loans.settings.membersCanAsk")} hint={t("loans.settings.membersCanAskHint")} checked={settings.members_can_ask} disabled={saving} onChange={(checked) => void save({ members_can_ask: checked })} />
          {/* They still count for what is open when asking is switched off. */}
          {settings.members_can_ask && (
            <>
              <SwitchRow id="loans-only-admins-decide" label={t("loans.settings.onlyAdminsDecide")} hint={t("loans.settings.onlyAdminsDecideHint")} checked={settings.only_admins_decide} disabled={saving} onChange={(checked) => void save({ only_admins_decide: checked })} />
              <SwitchRow id="loans-only-editors-hand-out" label={t("loans.settings.onlyEditorsHandOut")} hint={t("loans.settings.onlyEditorsHandOutHint")} checked={settings.only_editors_hand_out} disabled={saving} onChange={(checked) => void save({ only_editors_hand_out: checked })} />
            </>
          )}
          <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 p-4">
            <div className="min-w-0 flex-1 basis-60">
              <p className="font-medium">{t("loans.settings.reminders")}</p>
              <p className="text-muted-foreground">{t("loans.settings.remindersHint")}</p>
            </div>
            <Select value={String(settings.reminder_days)} disabled={saving} items={reminders} onValueChange={(value) => void save({ reminder_days: Number(value) as LoanSettings["reminder_days"] })}>
              <SelectTrigger aria-label={t("loans.settings.reminders")}><SelectValue /></SelectTrigger>
              <SelectContent>
                {reminders.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
        </div>
      </section>

      <section className="grid gap-3" aria-labelledby="loans-settings-checklists">
        <div>
          <h3 id="loans-settings-checklists" className="text-base font-semibold">{t("loans.checklists.title")}</h3>
          <p className="text-muted-foreground">{t("loans.checklists.description")}</p>
        </div>
        <div className="divide-y rounded-xl border">
          {(Object.keys(CHECKLIST_SETTINGS) as ChecklistKind[]).map((kind) => (
            <SwitchRow
              key={kind} id={`loans-checklists-${kind}`}
              label={t(`loans.checklists.kinds.${kind}.title`)} hint={t(`loans.checklists.kinds.${kind}.hint`)}
              checked={settings[CHECKLIST_SETTINGS[kind]]} disabled={saving}
              onChange={(checked) => void save({ [CHECKLIST_SETTINGS[kind]]: checked })}
            />
          ))}
        </div>
        {/* The lists themselves are content: they stay on their own page. */}
        <Link to="/app/loans/checklists" className={cn(buttonVariants({ variant: "outline" }), "justify-self-start")}><ListChecksIcon />{t("loans.settings.toChecklists")}</Link>
      </section>
    </div>
  )
}

function SwitchRow({ id, label, hint, checked, disabled, onChange }: {
  id: string
  label: string
  hint: string
  checked: boolean
  disabled: boolean
  onChange: (checked: boolean) => void
}) {
  return (
    <div className="flex items-start justify-between gap-4 p-4">
      <label htmlFor={id}>
        <span className="block font-medium">{label}</span>
        <span className="block text-muted-foreground">{hint}</span>
      </label>
      <Switch id={id} checked={checked} disabled={disabled} onCheckedChange={(next: boolean) => onChange(next)} />
    </div>
  )
}
