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
