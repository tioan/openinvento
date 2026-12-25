import { BanknoteIcon } from "lucide-react"

import { registerPage, registerPublicOffer, registerPublicPage, registerSlot } from "@/slots/slot-manager"

import CollectionOffer from "./CollectionOffer"
import OfferCard from "./OfferCard"
import PublicPurchasePage from "./PublicPurchasePage"
import PublicSalesPage from "./PublicSalesPage"
import SalesPage from "./SalesPage"

registerPage({
  module: "sales",
  path: "sales",
  component: SalesPage,
  titleKey: "modules.sales.name",
  sidebar: { icon: BanknoteIcon },
})
registerPublicPage({ module: "sales", path: ":token", component: PublicSalesPage })
registerPublicPage({ module: "sales", path: "requests/:token", component: PublicPurchasePage })
registerPublicOffer("sales", CollectionOffer)
registerSlot("entry-details", "sales", OfferCard)
