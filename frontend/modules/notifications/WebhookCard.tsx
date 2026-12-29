import { useState } from "react"
import { useTranslation } from "react-i18next"
import { KeyRound, Send, Trash2 } from "lucide-react"

import CopyLink from "@/components/public-link/CopyLink"
import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { requestErrorText, webhooksApi, type NotificationKind, type Webhook } from "./api"
import KindChoice from "./KindChoice"
import WebhookDeliveries from "./WebhookDeliveries"

export default function WebhookCard({ inventoryUuid, webhook, kinds, onChange, onDelete }: {
  inventoryUuid: string
  webhook: Webhook
  kinds: NotificationKind[]
  onChange: (webhook: Webhook) => void
  onDelete: () => void
}) {
  const { t } = useTranslation()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [url, setUrl] = useState("")
  const [changingUrl, setChangingUrl] = useState(false)
  const [showDeliveries, setShowDeliveries] = useState(false)
  // A new number loads the list again.
  const [version, setVersion] = useState(0)

  async function run(action: () => Promise<void>) {
    setSaving(true)
    setError("")
    try {
      await action()
    } catch (reason) {
      setError(requestErrorText(t, reason))
    } finally {
      setSaving(false)
    }
  }

  async function newKey() {
    if (!await askConfirm({
      title: t("modules.notifications.webhooks.newKeyQuestion.title"),
      text: t("modules.notifications.webhooks.newKeyQuestion.text"),
      action: t("modules.notifications.webhooks.newKey"),
      destructive: true,
    })) return
    void run(async () => onChange(await webhooksApi.newKey(inventoryUuid, webhook.id)))
  }

  async function remove() {
    if (!await askConfirm({
      title: t("modules.notifications.webhooks.deleteQuestion.title"),
      text: t("modules.notifications.webhooks.deleteQuestion.text", { name: webhook.name }),
      action: t("actions.delete"),
      destructive: true,
    })) return
    void run(async () => { await webhooksApi.delete(inventoryUuid, webhook.id); onDelete() })
  }

  // The key stays on the page until the page is left, also when something else is changed meanwhile.
  const change = (changed: Webhook) => onChange({ ...changed, signing_key: changed.signing_key ?? webhook.signing_key })
  const update = (changes: Parameters<typeof webhooksApi.update>[2]) =>
    run(async () => change(await webhooksApi.update(inventoryUuid, webhook.id, changes)))

  async function saveUrl(event: React.FormEvent) {
    event.preventDefault()
    await run(async () => {
      change(await webhooksApi.update(inventoryUuid, webhook.id, { url: url.trim() }))
      setUrl("")
      setChangingUrl(false)
    })
  }

  return (
    <li className="grid gap-4 rounded-lg border p-4" data-testid="webhook">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h3 className="font-medium break-words">{webhook.name}</h3>
          <p className="text-sm text-muted-foreground break-all">{webhook.host}</p>
        </div>
        <Switch
          aria-label={t("modules.notifications.webhooks.enable", { name: webhook.name })}
          checked={webhook.enabled}
          disabled={saving}
          onCheckedChange={(enabled) => void update({ enabled })}
        />
      </div>

      {webhook.signing_key && <div className="grid gap-2 rounded-lg bg-muted p-3 text-sm">
        <strong>{t("modules.notifications.webhooks.keyOnce")}</strong>
        <CopyLink
          link={webhook.signing_key}
          label={t("modules.notifications.webhooks.key")}
          texts={{
            copy: t("modules.notifications.webhooks.copyKey"),
            copied: t("modules.notifications.webhooks.keyCopied"),
            failed: t("modules.notifications.webhooks.keyCopyFailed"),
          }}
        />
      </div>}
      {webhook.needs_url && <p role="alert" className="text-sm text-destructive">{t("modules.notifications.errors.url_unreadable")}</p>}

      <KindChoice
        title={t("modules.notifications.webhooks.events")}
        kinds={kinds}
        chosen={webhook.kinds}
        disabled={saving}
        onChange={(chosen) => void update({ kinds: chosen })}
      />

      {(changingUrl || webhook.needs_url) && <form onSubmit={(event) => void saveUrl(event)} className="flex flex-col gap-2 sm:flex-row">
        <Input
          aria-label={t("modules.notifications.newUrl")}
          placeholder={t("modules.notifications.newUrl")}
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          maxLength={2000}
          autoComplete="off"
          spellCheck={false}
        />
        <Button type="submit" disabled={saving || !url.trim()}>{t("save")}</Button>
      </form>}

      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" size="sm" disabled={saving || webhook.needs_url} onClick={() => void run(async () => {
          await webhooksApi.test(inventoryUuid, webhook.id)
          setShowDeliveries(true)
          setVersion((current) => current + 1)
        })}>
          <Send />{t("modules.notifications.sendTest")}
        </Button>
        {!webhook.needs_url && !changingUrl && <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => setChangingUrl(true)}>
          {t("modules.notifications.changeUrl")}
        </Button>}
        <Button type="button" variant="outline" size="sm" disabled={saving || webhook.needs_url} onClick={() => void newKey()}>
          <KeyRound />{t("modules.notifications.webhooks.newKey")}
        </Button>
        <Button type="button" variant="ghost" size="sm" disabled={saving} onClick={() => void remove()}>
          <Trash2 />{t("actions.delete")}
        </Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}

      <div className="grid gap-2 border-t pt-3">
        <Button type="button" variant="ghost" size="sm" className="w-fit px-0" aria-expanded={showDeliveries} onClick={() => setShowDeliveries(!showDeliveries)}>
          {t(showDeliveries ? "modules.notifications.webhooks.hideDeliveries" : "modules.notifications.webhooks.showDeliveries")}
        </Button>
        {showDeliveries && <WebhookDeliveries key={version} inventoryUuid={inventoryUuid} webhookId={webhook.id} kinds={kinds} onError={setError} />}
      </div>
    </li>
  )
}
