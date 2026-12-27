import { BanknoteIcon } from "lucide-react"

import { registerPage, registerPublicOffer, registerPublicPage, registerSettingPage, registerSlot } from "@/slots/slot-manager"

import CollectionOffer from "./CollectionOffer"
import OfferCard from "./OfferCard"
import PublicPurchasePage from "./PublicPurchasePage"
import PublicSalesPage from "./PublicSalesPage"
import SalesPage from "./SalesPage"
import SalesSettingsPage from "./SalesSettingsPage"

registerPage({
  module: "sales",
  path: "sales",
  component: SalesPage,
  titleKey: "modules.sales.name",
  sidebar: { icon: BanknoteIcon },
})
registerSettingPage({
  module: "sales",
  path: "sales",
  component: SalesSettingsPage,
  titleKey: "modules.sales.name",
  descriptionKey: "sales.settings.menuDescription",
  icon: BanknoteIcon,
  // It has its own rules: the owner of the public page needn't be an admin.
  action: "read",
})
registerPublicPage({ module: "sales", path: ":token", component: PublicSalesPage })
registerPublicPage({ module: "sales", path: "requests/:token", component: PublicPurchasePage })
registerPublicOffer("sales", CollectionOffer)
registerSlot("entry-details", "sales", OfferCard)
