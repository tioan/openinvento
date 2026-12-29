import { useLocation, useSearchParams } from "react-router"

import type { ListedKit, SalesSettings } from "./api"

/** The part of the inventory settings for sales. */
export const SETTINGS_PATH = "/app/inventory-settings/sales"

export type OfferedKit = ListedKit & { offer: NonNullable<ListedKit["offer"]> }

/** One that is sold out stays as long as some are held. */
export const isOffered = (kit: ListedKit): kit is OfferedKit => kit.offer !== null && (!kit.offer.ended_at || kit.offer.holds.length > 0)

/** Whether there is a kit for sale, or one that could be offered. */
export const hasKitSection = (kits: ListedKit[], canOffer: boolean) => kits.some((kit) => canOffer || isOffered(kit))

/** Whether there is anything to see or to change about the public page. */
export function hasPublicSection(settings: SalesSettings, canPublish: boolean) {
  const { is_owner: isOwner, can_manage: canManage, can_take_over: canTakeOver } = settings.permissions
  return isOwner || (canManage && canPublish) || canTakeOver || settings.is_public
}

export type SalesList = "offers" | "kits" | "sold"

/** The lists of the sales page that have something in them. */
export function salesLists(kits: ListedKit[], canOffer: boolean): SalesList[] {
  return hasKitSection(kits, canOffer) ? ["offers", "kits", "sold"] : ["offers", "sold"]
}

/** The shown list is part of the address, so it is still shown on the way back from an article. */
export function useSalesList(lists: SalesList[]) {
  const [searchParams, setSearchParams] = useSearchParams()
  const { hash } = useLocation()
  // The page of an article links to its kits.
  const wanted = searchParams.get("view") ?? (hash.startsWith("#kit-") ? "kits" : "offers")
  const list = lists.find((name) => name === wanted) ?? "offers"

  function open(next: SalesList) {
    setSearchParams((before) => {
      if (next === "offers") before.delete("view")
      else before.set("view", next)
      return before
    }, { replace: true, preventScrollReset: true })
  }

  return [list, open] as const
}
