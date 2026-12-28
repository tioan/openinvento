import { BanIcon, HandCoinsIcon } from "lucide-react"

import { registerListAction, registerPage, registerSlot } from "@/slots/slot-manager"

import CalendarPage from "./CalendarPage"
import ChecklistsPage from "./ChecklistsPage"
import EntryProblemsCard from "./EntryProblemsCard"
import KitsPage from "./KitsPage"
import LendableCard from "./LendableCard"
import { LendingOffDialog, LendingOnDialog } from "./LendableDialogs"
import LoansPage from "./LoansPage"
import ScanActions from "./ScanActions"

registerPage({ module: "loans", path: "loans", component: LoansPage, titleKey: "sidebar.loans", sidebar: { icon: HandCoinsIcon } })
registerPage({ module: "loans", path: "loans/calendar", component: CalendarPage, titleKey: "sidebar.loans" })
registerPage({ module: "loans", path: "loans/kits", component: KitsPage, titleKey: "sidebar.loans" })
registerPage({ module: "loans", path: "loans/checklists", component: ChecklistsPage, titleKey: "sidebar.loans", action: "admin" })
registerSlot("entry-details", "loans", LendableCard)
registerSlot("entry-details", "loans", EntryProblemsCard)
registerSlot("scan-actions", "loans", ScanActions)
registerListAction({
  module: "loans",
  id: "off",
  labelKey: "loans.lendable.turnOff.action",
  icon: BanIcon,
  entryTypes: ["article", "box"],
  component: LendingOffDialog,
})
registerListAction({
  module: "loans",
  id: "on",
  labelKey: "loans.lendable.turnOn.action",
  icon: HandCoinsIcon,
  entryTypes: ["article", "box"],
  component: LendingOnDialog,
})
