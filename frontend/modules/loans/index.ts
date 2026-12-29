import { HandCoinsIcon } from "lucide-react"

import { registerPage, registerSettingPage, registerSlot } from "@/slots/slot-manager"

import CalendarPage from "./CalendarPage"
import ChecklistsPage from "./ChecklistsPage"
import EntryProblemsCard from "./EntryProblemsCard"
import KitsPage from "./KitsPage"
import LoanSettingsPage from "./LoanSettingsPage"
import LoansPage from "./LoansPage"
import ScanActions from "./ScanActions"

registerPage({ module: "loans", path: "loans", component: LoansPage, titleKey: "sidebar.loans", sidebar: { icon: HandCoinsIcon } })
registerPage({ module: "loans", path: "loans/calendar", component: CalendarPage, titleKey: "sidebar.loans" })
registerPage({ module: "loans", path: "loans/kits", component: KitsPage, titleKey: "sidebar.loans" })
registerPage({ module: "loans", path: "loans/checklists", component: ChecklistsPage, titleKey: "sidebar.loans", action: "admin" })
registerSettingPage({
  module: "loans",
  path: "loans",
  component: LoanSettingsPage,
  titleKey: "modules.loans.name",
  descriptionKey: "loans.settings.menuDescription",
  icon: HandCoinsIcon,
})
registerSlot("entry-details", "loans", EntryProblemsCard)
registerSlot("scan-actions", "loans", ScanActions)
