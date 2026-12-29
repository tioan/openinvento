import type { TFunction } from "i18next"

import { ApiError, deleteData, fetchData, patchData, postData } from "@/utils/api/base"

export type Delivery = {
  uuid: string
  kind: string
  state: "pending" | "sending" | "sent" | "failed"
  attempts: number
  status_code: number | null
  /** A code, translated below modules.notifications.errors. */
  error: string
  created_at: string
  next_attempt_at: string
  finished_at: string | null
}

export type NotificationKind = { kind: string; module: string | null }

export type Channel = {
  id: number
  name: string
  type: "email" | "apprise"
  service: string
  host: string
  needs_url: boolean
  kinds: string[]
  enabled: boolean
  last_delivery: Delivery | null
}

export type ChannelList = {
  channels: Channel[]
  kinds: NotificationKind[]
  email: { address: string | null; problem: string | null }
  /** False: an administrator only allows emails, no services and webhooks. */
  own_targets_allowed: boolean
  sender_running: boolean | null
}

type ChannelInput = { name: string; type: Channel["type"]; url?: string; kinds: string[]; enabled: boolean }

const CHANNELS = "/api/outbound-notifications/channels/"

export const channelsApi = {
  list: () => fetchData<ChannelList>(CHANNELS),
  create: (channel: Pick<ChannelInput, "name" | "type" | "url">) => postData<Channel>(CHANNELS, channel),
  update: (id: number, changes: Partial<ChannelInput>) => patchData<Channel>(`${CHANNELS}${id}/`, changes),
  delete: (id: number) => deleteData(`${CHANNELS}${id}/`),
  test: (id: number) => postData<Delivery>(`${CHANNELS}${id}/test/`),
  delivery: (id: number, uuid: string) => fetchData<Delivery>(`${CHANNELS}${id}/deliveries/${uuid}/`),
}

export type Webhook = {
  id: number
  name: string
  host: string
  needs_url: boolean
  kinds: string[]
  enabled: boolean
  /** Only in the answer to the request that created the key. */
  signing_key: string | null
  last_delivery: Delivery | null
}

export type WebhookList = {
  webhooks: Webhook[]
  kinds: NotificationKind[]
  /** False: an administrator doesn't allow new webhooks. */
  own_targets_allowed: boolean
  sender_running: boolean | null
}

const webhooksPath = (inventory: string) => `/api/outbound-notifications/inventories/${inventory}/webhooks/`

export const webhooksApi = {
  list: (inventory: string) => fetchData<WebhookList>(webhooksPath(inventory)),
  create: (inventory: string, webhook: { name: string; url: string }) => postData<Webhook>(webhooksPath(inventory), webhook),
  update: (inventory: string, id: number, changes: Partial<{ name: string; url: string; kinds: string[]; enabled: boolean }>) =>
    patchData<Webhook>(`${webhooksPath(inventory)}${id}/`, changes),
  delete: (inventory: string, id: number) => deleteData(`${webhooksPath(inventory)}${id}/`),
  newKey: (inventory: string, id: number) => postData<Webhook>(`${webhooksPath(inventory)}${id}/key/`),
  test: (inventory: string, id: number) => postData<Delivery>(`${webhooksPath(inventory)}${id}/test/`),
  deliveries: (inventory: string, id: number) => fetchData<Delivery[]>(`${webhooksPath(inventory)}${id}/deliveries/`),
  sendAgain: (inventory: string, id: number, delivery: string) =>
    postData<Delivery>(`${webhooksPath(inventory)}${id}/deliveries/${delivery}/again/`),
}

/** Whether a message is still on its way. One that failed and is tried again much later isn't. */
export const isRunning = (delivery: Delivery) =>
  delivery.state === "sending" || (delivery.state === "pending" && delivery.attempts === 0)

/** The translation of an error code of the server, or null for one this version doesn't know. */
export function errorText(t: TFunction, code: string, params: Record<string, unknown> = {}) {
  return t(`modules.notifications.errors.${code}`, { ...params, defaultValue: "" }) || null
}

/** The server answers in English with a code. */
export function requestErrorText(t: TFunction, reason: unknown) {
  const payload = (reason instanceof ApiError && reason.payload && typeof reason.payload === "object" ? reason.payload : {}) as
    { code?: unknown; params?: Record<string, unknown> }
  const translated = typeof payload.code === "string" ? errorText(t, payload.code, payload.params) : null
  return translated ?? (reason instanceof Error ? reason.message : t("modules.notifications.requestFailed"))
}

/** A kind of a module without a text of its own goes by the name of the module. */
export function kindLabel(t: TFunction, { kind, module }: NotificationKind) {
  return t(`modules.notifications.kinds.${kind}`, { defaultValue: module ? t(`modules.${module}.name`, { defaultValue: kind }) : kind })
}
