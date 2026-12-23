import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Plus } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import type { SettingPageProps } from "@/slots/slot-manager"
import { requestErrorText, webhooksApi, type Webhook, type WebhookList } from "./api"
import WebhookCard from "./WebhookCard"

export default function WebhookSettings({ inventoryUuid }: SettingPageProps) {
  const { t } = useTranslation()
  const [data, setData] = useState<WebhookList | null>(null)
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const [name, setName] = useState("")
  const [url, setUrl] = useState("")

  useEffect(() => {
    let active = true
    webhooksApi.list(inventoryUuid).then(
      (list) => { if (active) { setData(list); setError("") } },
      (reason: unknown) => { if (active) setError(requestErrorText(t, reason)) },
    )
    return () => { active = false }
  }, [inventoryUuid, t])

  const setWebhooks = (change: (webhooks: Webhook[]) => Webhook[]) =>
    setData((current) => current && { ...current, webhooks: change(current.webhooks) })

  async function add(event: React.FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError("")
    try {
      const created = await webhooksApi.create(inventoryUuid, { name: name.trim(), url: url.trim() })
      setWebhooks((webhooks) => [...webhooks, created])
      setName("")
      setUrl("")
    } catch (reason) {
      setError(requestErrorText(t, reason))
    } finally {
      setSaving(false)
    }
  }

  if (!data) {
    return <p className="text-sm text-muted-foreground">{error || t("settings.inventory.loading")}</p>
  }

  return (
    <div className="grid max-w-2xl gap-8">
      {data.sender_running === false && <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-sm text-destructive">
        {t("modules.notifications.errors.sender_not_running")}
      </p>}
      {data.webhooks.length > 0 && <ul className="grid gap-4">
        {data.webhooks.map((webhook) => (
          <WebhookCard
            key={webhook.id}
            inventoryUuid={inventoryUuid}
            webhook={webhook}
            kinds={data.kinds}
            onChange={(changed) => setWebhooks((webhooks) => webhooks.map((item) => item.id === changed.id ? changed : item))}
            onDelete={() => setWebhooks((webhooks) => webhooks.filter((item) => item.id !== webhook.id))}
          />
        ))}
      </ul>}
      {data.own_targets_allowed ? <form onSubmit={(event) => void add(event)} className="grid gap-4 rounded-lg border p-4">
        <h3 className="text-lg font-semibold">{t("modules.notifications.webhooks.add")}</h3>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <Field>
          <FieldLabel htmlFor="webhook-name">{t("modules.notifications.nameLabel")}</FieldLabel>
          <Input id="webhook-name" value={name} onChange={(event) => setName(event.target.value)} maxLength={100} placeholder="Home Assistant" />
        </Field>
        <Field>
          <FieldLabel htmlFor="webhook-url">{t("modules.notifications.webhooks.url")}</FieldLabel>
          <Input id="webhook-url" type="url" value={url} onChange={(event) => setUrl(event.target.value)} maxLength={2000} placeholder="https://example.org/hook" autoComplete="off" spellCheck={false} />
          <FieldDescription>{t("modules.notifications.webhooks.urlHint")}</FieldDescription>
        </Field>
        <Button type="submit" className="w-fit" disabled={saving || !name.trim() || !url.trim()}><Plus />{t("modules.notifications.webhooks.add")}</Button>
      </form> : <p className="text-sm text-muted-foreground">{t("modules.notifications.errors.own_targets_disabled")}</p>}
    </div>
  )
}
