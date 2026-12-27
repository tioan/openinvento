import type { TFunction } from "i18next"

import type { InventoryEntry } from "@/utils/api/inventory"
import { getNotFoundReason } from "@/utils/scan-code"

/** What a series of scans goes on with after a label got its entry. It is in the address, so it survives a reload. */
export type LabelSeries = {
  /** Everything goes in here. */
  place?: string
  /** The codes come from a barcode scanner instead of the camera. */
  external?: boolean
}

/** Handed over to the page of a label once it has its entry. */
export type AssignedState = { assigned: Pick<InventoryEntry, "uuid" | "name" | "type"> }

export const assignedState = ({ uuid, name, type }: AssignedState["assigned"]): AssignedState => ({ assigned: { uuid, name, type } })

export function readSeries(params: URLSearchParams): LabelSeries {
  return { place: params.get("place") || undefined, external: params.get("scanner") === "external" }
}

function writeSeries(params: URLSearchParams, { place, external }: LabelSeries) {
  if (place) params.set("place", place)
  if (external) params.set("scanner", "external")
  return params.size > 0 ? `?${params}` : ""
}

/** The page that asks what a label from a batch is on. */
export const assignLabelPath = (code: string, series: LabelSeries = {}) =>
  `/app/assign-label/${encodeURIComponent(code)}${writeSeries(new URLSearchParams(), series)}`

type Place = Pick<InventoryEntry, "uuid" | "type"> & { area?: string | null; shelf?: string | null }

/** Where something is that is put into a place, as the forms have it. */
export const locationIn = (place: Place) => ({
  area: (place.type === "area" ? place.uuid : place.area) ?? "",
  shelf: (place.type === "shelf" ? place.uuid : place.shelf) ?? null,
  parent_box: place.type === "box" ? place.uuid : null,
})

/** The form for a new article that gets the label. */
export function newArticlePath(code: string, place: Place | null, series: LabelSeries = {}) {
  const params = new URLSearchParams({ label: code })
  if (place?.type === "box" || place?.type === "shelf") params.set(place.type, place.uuid)
  const area = place && locationIn(place).area
  return `/app/${area ? `areas/${area}/` : ""}articles/new${writeSeries(params, series)}`
}

/** Why an entry wasn't created with a label, or didn't get one. */
export function labelErrorMessage(t: TFunction, reason: unknown, fallback: string) {
  // The label was free a moment ago, so somebody has voided it since.
  if (getNotFoundReason(reason)?.kind === "unknown") return t("assignLabel.gone")
  return reason instanceof Error ? reason.message : fallback
}
