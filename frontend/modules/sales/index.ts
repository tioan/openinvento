import { BanknoteIcon } from "lucide-react"

import { registerPage, registerSlot } from "@/slots/slot-manager"

import OfferCard from "./OfferCard"
import SalesPage from "./SalesPage"

registerPage({
  module: "sales",
  path: "sales",
  component: SalesPage,
  titleKey: "modules.sales.name",
  sidebar: { icon: BanknoteIcon },
})
registerSlot("entry-details", "sales", OfferCard)
