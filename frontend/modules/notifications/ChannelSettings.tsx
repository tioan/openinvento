import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Mail, Plus } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { channelsApi, errorText, requestErrorText, type Channel, type ChannelList } from "./api"
import ChannelCard from "./ChannelCard"

const SERVICES_URL = "https://github.com/caronc/apprise/wiki"

export default function ChannelSettings() {
  const { t } = useTranslation()
  const [data, setData] = useState<ChannelList | null>(null)
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  const [name, setName] = useState("")
  const [url, setUrl] = useState("")

  useEffect(() => {
    let active = true
    channelsApi.list().then(
      (list) => { if (active) setData(list) },
      (reason: unknown) => { if (active) setError(requestErrorText(t, reason)) },
    )
    return () => { active = false }
  }, [t])

  const setChannels = (change: (channels: Channel[]) => Channel[]) =>
    setData((current) => current && { ...current, channels: change(current.channels) })

  async function add(channel: Parameters<typeof channelsApi.create>[0]) {
    setSaving(true)
    setError("")
    try {
      const created = await channelsApi.create(channel)
      setChannels((channels) => [...channels, created])
      return true
    } catch (reason) {
      setError(requestErrorText(t, reason))
      return false
    } finally {
      setSaving(false)
    }
  }

  async function addService(event: React.FormEvent) {
    event.preventDefault()
    if (await add({ type: "apprise", name: name.trim(), url: url.trim() })) {
      setName("")
      setUrl("")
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

      {data.channels.length > 0 && <ul className="grid gap-4">
        {data.channels.map((channel) => (
          <ChannelCard
            key={channel.id}
            channel={channel}
            kinds={data.kinds}
            emailAddress={data.email.address}
            onChange={(changed) => setChannels((channels) => channels.map((item) => item.id === changed.id ? changed : item))}
            onDelete={() => setChannels((channels) => channels.filter((item) => item.id !== channel.id))}
          />
        ))}
      </ul>}

      <section className="grid gap-5">
        <h3 className="text-lg font-semibold">{t("modules.notifications.add")}</h3>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        {!data.channels.some((channel) => channel.type === "email") && <div className="grid gap-2">
          <Button
            type="button"
            variant="outline"
            className="w-fit"
            disabled={saving || data.email.problem !== null}
            onClick={() => void add({ type: "email", name: t("modules.notifications.emailName") })}
          >
            <Mail />{t("modules.notifications.addEmail")}
          </Button>
          <p className="text-sm text-muted-foreground">
            {data.email.problem
              ? errorText(t, data.email.problem) ?? data.email.problem
              : t("modules.notifications.addEmailHint", { address: data.email.address })}
          </p>
        </div>}

        {data.own_targets_allowed ? <form onSubmit={(event) => void addService(event)} className="grid gap-4 rounded-lg border p-4">
          <Field>
            <FieldLabel htmlFor="channel-name">{t("modules.notifications.nameLabel")}</FieldLabel>
            <Input id="channel-name" value={name} onChange={(event) => setName(event.target.value)} maxLength={100} placeholder={t("modules.notifications.namePlaceholder")} />
          </Field>
          <Field>
            <FieldLabel htmlFor="channel-url">{t("modules.notifications.url")}</FieldLabel>
            <Input id="channel-url" value={url} onChange={(event) => setUrl(event.target.value)} maxLength={2000} placeholder="ntfy://ntfy.example.org/topic" autoComplete="off" spellCheck={false} />
            <FieldDescription>
              {t("modules.notifications.urlHint")}{" "}
              <a href={SERVICES_URL} target="_blank" rel="noreferrer" className="underline">{t("modules.notifications.servicesLink")}</a>
            </FieldDescription>
          </Field>
          <Button type="submit" className="w-fit" disabled={saving || !name.trim() || !url.trim()}><Plus />{t("modules.notifications.addService")}</Button>
        </form> : <p className="text-sm text-muted-foreground">{t("modules.notifications.errors.own_targets_disabled")}</p>}
      </section>
    </div>
  )
}
