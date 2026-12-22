import { BanknoteIcon } from "lucide-react"

import { registerPage, registerPublicPage, registerSlot } from "@/slots/slot-manager"

import OfferCard from "./OfferCard"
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
registerSlot("entry-details", "sales", OfferCard)
