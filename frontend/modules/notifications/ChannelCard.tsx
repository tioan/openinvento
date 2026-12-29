import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { Send, Trash2 } from "lucide-react"

import { askConfirm } from "@/components/confirm/confirm"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { channelsApi, errorText, requestErrorText, type Channel, type Delivery, type NotificationKind } from "./api"
import KindChoice from "./KindChoice"

const POLL_MS = 1000
// The server gives up on a message after a minute.
const MAX_POLLS = 75

export default function ChannelCard({ channel, kinds, emailAddress, onChange, onDelete }: {
  channel: Channel
  kinds: NotificationKind[]
  emailAddress: string | null
  onChange: (channel: Channel) => void
  onDelete: () => void
}) {
  const { t } = useTranslation()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [url, setUrl] = useState("")
  const [changingUrl, setChangingUrl] = useState(false)
  const [test, setTest] = useState<Delivery | "timeout" | null>(null)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const testing = test !== null && test !== "timeout" && (test.state === "pending" || test.state === "sending")
  const lastFailed = channel.last_delivery?.error && channel.last_delivery.kind !== "test" ? channel.last_delivery : null
  const target = channel.type === "email" ? emailAddress : [channel.service, channel.host].filter(Boolean).join(" · ")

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

  async function remove() {
    if (!await askConfirm({
      title: t("modules.notifications.deleteQuestion.title"),
      text: t("modules.notifications.deleteQuestion.text", { name: channel.name }),
      action: t("actions.delete"),
      destructive: true,
    })) return
    void run(async () => { await channelsApi.delete(channel.id); onDelete() })
  }

  const update = (changes: Parameters<typeof channelsApi.update>[1]) =>
    run(async () => onChange(await channelsApi.update(channel.id, changes)))

  async function saveUrl(event: React.FormEvent) {
    event.preventDefault()
    await run(async () => {
      onChange(await channelsApi.update(channel.id, { url: url.trim() }))
      setUrl("")
      setChangingUrl(false)
      setTest(null)
    })
  }

  async function sendTest() {
    setTest(null)
    await run(async () => {
      let delivery = await channelsApi.test(channel.id)
      setTest(delivery)
      for (let polls = 0; delivery.state === "pending" || delivery.state === "sending"; polls++) {
        if (polls === MAX_POLLS) return setTest("timeout")
        await new Promise((resolve) => window.setTimeout(resolve, POLL_MS))
        if (!mounted.current) return
        delivery = await channelsApi.delivery(channel.id, delivery.uuid)
        setTest(delivery)
      }
    })
  }

  return (
    <li className="grid gap-4 rounded-lg border p-4" data-testid="notification-channel">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h3 className="font-medium break-words">{channel.name}</h3>
          <p className="text-sm text-muted-foreground break-all">{target}</p>
        </div>
        <Switch
          aria-label={t("modules.notifications.enableChannel", { name: channel.name })}
          checked={channel.enabled}
          disabled={saving}
          onCheckedChange={(enabled) => void update({ enabled })}
        />
      </div>

      {channel.needs_url && <p role="alert" className="text-sm text-destructive">{t("modules.notifications.errors.url_unreadable")}</p>}
      {lastFailed && <p className="text-sm text-destructive">
        {t(lastFailed.state === "failed" ? "modules.notifications.lastFailed" : "modules.notifications.lastRetry", {
          error: errorText(t, lastFailed.error) ?? lastFailed.error,
        })}
      </p>}

      <KindChoice title={t("modules.notifications.kindsTitle")} kinds={kinds} chosen={channel.kinds} disabled={saving} onChange={(chosen) => void update({ kinds: chosen })} />

      {(changingUrl || channel.needs_url) && <form onSubmit={(event) => void saveUrl(event)} className="flex flex-col gap-2 sm:flex-row">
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
        <Button type="button" variant="outline" size="sm" disabled={saving || channel.needs_url} onClick={() => void sendTest()}>
          <Send />{t("modules.notifications.sendTest")}
        </Button>
        {channel.type === "apprise" && !channel.needs_url && !changingUrl && <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => setChangingUrl(true)}>
          {t("modules.notifications.changeUrl")}
        </Button>}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={saving}
          onClick={() => void remove()}
        >
          <Trash2 />{t("actions.delete")}
        </Button>
      </div>

      <p role="status" className="text-sm empty:hidden">
        {testing && t("modules.notifications.testRunning")}
        {test === "timeout" && t("modules.notifications.testTimeout")}
        {test !== null && test !== "timeout" && test.state === "sent" && t("modules.notifications.testSent")}
        {test !== null && test !== "timeout" && test.state === "failed" && <span className="text-destructive">
          {errorText(t, test.error) ?? test.error}{test.status_code !== null && ` (${test.status_code})`}
        </span>}
      </p>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </li>
  )
}
