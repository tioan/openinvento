import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import type { PublicOfferProps } from "@/slots/slot-manager"

import { ASK_PARAM, COLLECTION_PARAM, publicSalesPath, type PublicItem } from "./api"
import { priceLabel } from "./prices"

type Page = { token: string; currency: string; takes_requests: boolean; group: string }
type Offer = Pick<PublicItem, "id" | "price" | "negotiable" | "pieces" | "state">

/** The price of an entry on the public page of a collection. "Interested" goes on at the sales page. */
export default function CollectionOffer({ name, compact, ...props }: PublicOfferProps) {
  const { t, i18n } = useTranslation()
  // From offers_for_collections() in the backend of this module.
  const page = props.page as Page
  const offer = props.offer as Offer
  const price = t("sales.public.forSale", { price: priceLabel(offer, page.currency, t, i18n.language) })
  const pieces = `${offer.state === "reserved" ? `${t("sales.public.state.reserved")} · ` : ""}${t("sales.public.pieces", { count: offer.pieces })}`
  const sales = publicSalesPath(page.token, { [COLLECTION_PARAM]: page.group, [ASK_PARAM]: offer.id })
  const label = t("sales.requests.interestedIn", { name })
  // In a table, there is room for a line.
  if (compact) {
    return (
      <p className="flex flex-wrap items-baseline gap-x-2 font-normal">
        <span>{price} · <span className="text-muted-foreground">{pieces}</span></span>
        {page.takes_requests && <Link to={sales} className="underline underline-offset-4 hover:text-primary" aria-label={label}>{t("sales.requests.interested")}</Link>}
      </p>
    )
  }
  return (
    <div className="grid gap-2 border-t p-3 text-sm">
      <p className="font-medium">{price}</p>
      <p className="text-muted-foreground">{pieces}</p>
      {page.takes_requests && (
        <Link
          to={sales}
          className={cn(buttonVariants({ variant: "outline", size: "sm" }), "h-auto min-h-8 w-full py-1 whitespace-normal")}
          aria-label={label}
        >
          {t("sales.requests.interested")}
        </Link>
      )}
    </div>
  )
}
