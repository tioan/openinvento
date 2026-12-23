import { useCallback, useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { RotateCw } from "lucide-react"

import { Button } from "@/components/ui/button"
import { errorText, isRunning, kindLabel, requestErrorText, webhooksApi, type Delivery, type NotificationKind } from "./api"

const POLL_MS = 1500
// The page stops asking after a while, for example if the task scheduler isn't running.
const MAX_POLLS = 60

/** The last requests to a webhook. Asks again while one of them is on its way. */
export default function WebhookDeliveries({ inventoryUuid, webhookId, kinds, onError }: {
  inventoryUuid: string
  webhookId: number
  kinds: NotificationKind[]
  onError: (message: string) => void
}) {
  const { t, i18n } = useTranslation()
  const [deliveries, setDeliveries] = useState<Delivery[] | null>(null)
  const [polls, setPolls] = useState(0)

  const load = useCallback(
    () => webhooksApi.deliveries(inventoryUuid, webhookId).then(setDeliveries, (reason: unknown) => onError(requestErrorText(t, reason))),
    [inventoryUuid, webhookId, onError, t],
  )
  useEffect(() => { void load() }, [load])
  useEffect(() => {
    if (!deliveries?.some(isRunning) || polls >= MAX_POLLS) return
    const timer = window.setTimeout(() => { setPolls((count) => count + 1); void load() }, POLL_MS)
    return () => window.clearTimeout(timer)
  }, [deliveries, polls, load])

  async function sendAgain(delivery: Delivery) {
    onError("")
    try {
      const created = await webhooksApi.sendAgain(inventoryUuid, webhookId, delivery.uuid)
      setPolls(0)
      setDeliveries((current) => [created, ...(current ?? [])])
    } catch (reason) {
      onError(requestErrorText(t, reason))
    }
  }

  function eventLabel(delivery: Delivery) {
    if (delivery.kind === "test") return t("modules.notifications.webhooks.testEvent")
    if (!delivery.kind) return t("modules.notifications.webhooks.leftOutEvent")
    return kindLabel(t, kinds.find((kind) => kind.kind === delivery.kind) ?? { kind: delivery.kind, module: null })
  }

  if (!deliveries) return null
  if (deliveries.length === 0) return <p className="text-sm text-muted-foreground">{t("modules.notifications.webhooks.noDeliveries")}</p>
  return (
    <ul className="divide-y text-sm" data-testid="webhook-deliveries">
      {deliveries.map((delivery) => (
        <li key={delivery.uuid} className="flex items-center justify-between gap-3 py-2">
          <div className="min-w-0">
            <p>{eventLabel(delivery)}</p>
            <p className="text-muted-foreground">
              {new Date(delivery.created_at).toLocaleString(i18n.language)}
              {" · "}
              <span className={delivery.error ? "text-destructive" : undefined}>
                {t(`modules.notifications.states.${delivery.state}`)}
                {delivery.error && `: ${errorText(t, delivery.error) ?? delivery.error}`}
                {delivery.status_code !== null && ` (${delivery.status_code})`}
              </span>
            </p>
          </div>
          {delivery.finished_at && <Button type="button" variant="ghost" size="sm" onClick={() => void sendAgain(delivery)}>
            <RotateCw />{t("modules.notifications.webhooks.sendAgain")}
          </Button>}
        </li>
      ))}
    </ul>
  )
}
