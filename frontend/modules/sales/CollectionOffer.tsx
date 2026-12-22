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
export default function CollectionOffer({ name, ...props }: PublicOfferProps) {
  const { t, i18n } = useTranslation()
  // From offers_for_collections() in the backend of this module.
  const page = props.page as Page
  const offer = props.offer as Offer
  return (
    <div className="grid gap-2 border-t p-3 text-sm">
      <p className="font-medium">{t("sales.public.forSale", { price: priceLabel(offer, page.currency, t, i18n.language) })}</p>
      <p className="text-muted-foreground">
        {offer.state === "reserved" && `${t("sales.public.state.reserved")} · `}{t("sales.public.pieces", { count: offer.pieces })}
      </p>
      {page.takes_requests && (
        <Link
          to={publicSalesPath(page.token, { [COLLECTION_PARAM]: page.group, [ASK_PARAM]: offer.id })}
          className={cn(buttonVariants({ variant: "outline", size: "sm" }), "h-auto min-h-8 w-full py-1 whitespace-normal")}
          aria-label={t("sales.requests.interestedIn", { name })}
        >
          {t("sales.requests.interested")}
        </Link>
      )}
    </div>
  )
}
