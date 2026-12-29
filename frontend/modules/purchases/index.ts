import { ReceiptTextIcon } from "lucide-react"

import { registerPage, registerSettingPage, registerSlot } from "@/slots/slot-manager"

import DashboardValue from "./DashboardValue"
import EntryCards from "./EntryCards"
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
  // It has its own rules, and tells everybody what they may do.
  action: "read",
})
registerSlot("entry-details", "purchases", EntryCards)
registerSlot("dashboard", "purchases", DashboardValue)
