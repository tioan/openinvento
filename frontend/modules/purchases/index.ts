import { ReceiptTextIcon } from "lucide-react"

import { registerPage, registerSettingPage, registerSlot } from "@/slots/slot-manager"

import PurchasesCard from "./PurchasesCard"
import PurchaseSettingsPage from "./PurchaseSettingsPage"
import PurchasesPage from "./PurchasesPage"

registerPage({
  module: "purchases",
  path: "purchases",
  component: PurchasesPage,
  titleKey: "modules.purchases.name",
  sidebar: { icon: ReceiptTextIcon },
})
registerSettingPage({
  module: "purchases",
  path: "purchases",
  component: PurchaseSettingsPage,
  titleKey: "modules.purchases.name",
  descriptionKey: "purchases.settings.menuDescription",
  icon: ReceiptTextIcon,
})
registerSlot("entry-details", "purchases", PurchasesCard)
