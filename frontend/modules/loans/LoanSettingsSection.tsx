import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"

import { loansApi, REMINDER_DAYS, type LoanSettings } from "./api"

type LoanSettingsSectionProps = {
  inventory: string
  onError: (message: string | null) => void
}

/** Settings of the loans module for one inventory. */
export default function LoanSettingsSection({ inventory, onError }: LoanSettingsSectionProps) {
  const { t } = useTranslation()
  const [settings, setSettings] = useState<LoanSettings | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let active = true
    // Without the settings the section stays hidden; the rest of the page works without them.
    loansApi.getSettings(inventory).then((loaded) => { if (active) setSettings(loaded) }).catch(() => undefined)
    return () => { active = false }
  }, [inventory])

  async function save(change: Partial<LoanSettings>) {
    setSaving(true)
    onError(null)
    try {
      setSettings(await loansApi.updateSettings(inventory, change))
    } catch {
      onError(t("loans.errors.settings"))
    } finally {
      setSaving(false)
    }
  }

  if (!settings) return null

  const reminders = REMINDER_DAYS.map((days) => ({
    value: String(days),
    label: days === 0 ? t("loans.settings.remindersOff") : t("loans.settings.reminderDays", { count: days }),
  }))

  return (
    <div className="divide-y rounded-xl border text-sm">
      <div className="flex items-start justify-between gap-4 p-4">
        <label htmlFor="loans-show-names">
          <span className="block font-medium">{t("loans.settings.showNames")}</span>
          <span className="block text-muted-foreground">{t("loans.settings.showNamesHint")}</span>
        </label>
        <Switch id="loans-show-names" checked={settings.show_names} disabled={saving} onCheckedChange={(checked: boolean) => void save({ show_names: checked })} />
      </div>
      <div className="flex items-start justify-between gap-4 p-4">
        <label htmlFor="loans-ask-on-return">
          <span className="block font-medium">{t("loans.settings.askOnReturn")}</span>
          <span className="block text-muted-foreground">{t("loans.settings.askOnReturnHint")}</span>
        </label>
        <Switch id="loans-ask-on-return" checked={settings.ask_on_return} disabled={saving} onCheckedChange={(checked: boolean) => void save({ ask_on_return: checked })} />
      </div>
      <div className="flex items-start justify-between gap-4 p-4">
        <label htmlFor="loans-only-own-returns">
          <span className="block font-medium">{t("loans.settings.onlyOwnReturns")}</span>
          <span className="block text-muted-foreground">{t("loans.settings.onlyOwnReturnsHint")}</span>
        </label>
        <Switch id="loans-only-own-returns" checked={settings.only_own_returns} disabled={saving} onCheckedChange={(checked: boolean) => void save({ only_own_returns: checked })} />
      </div>
      <div className="flex items-start justify-between gap-4 p-4">
        <label htmlFor="loans-members-can-ask">
          <span className="block font-medium">{t("loans.settings.membersCanAsk")}</span>
          <span className="block text-muted-foreground">{t("loans.settings.membersCanAskHint")}</span>
        </label>
        <Switch id="loans-members-can-ask" checked={settings.members_can_ask} disabled={saving} onCheckedChange={(checked: boolean) => void save({ members_can_ask: checked })} />
      </div>
      {/* They still count for what is open when asking is switched off. */}
      {settings.members_can_ask && (
        <>
          <div className="flex items-start justify-between gap-4 p-4">
            <label htmlFor="loans-only-admins-decide">
              <span className="block font-medium">{t("loans.settings.onlyAdminsDecide")}</span>
              <span className="block text-muted-foreground">{t("loans.settings.onlyAdminsDecideHint")}</span>
            </label>
            <Switch id="loans-only-admins-decide" checked={settings.only_admins_decide} disabled={saving} onCheckedChange={(checked: boolean) => void save({ only_admins_decide: checked })} />
          </div>
          <div className="flex items-start justify-between gap-4 p-4">
            <label htmlFor="loans-only-editors-hand-out">
              <span className="block font-medium">{t("loans.settings.onlyEditorsHandOut")}</span>
              <span className="block text-muted-foreground">{t("loans.settings.onlyEditorsHandOutHint")}</span>
            </label>
            <Switch id="loans-only-editors-hand-out" checked={settings.only_editors_hand_out} disabled={saving} onCheckedChange={(checked: boolean) => void save({ only_editors_hand_out: checked })} />
          </div>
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
  )
}
