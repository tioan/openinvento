import { HandCoinsIcon } from "lucide-react"

import { registerPage, registerSlot } from "@/slots/slot-manager"

import CalendarPage from "./CalendarPage"
import ChecklistsPage from "./ChecklistsPage"
import EntryNotesCard from "./EntryNotesCard"
import EntryProblemsCard from "./EntryProblemsCard"
import KitsPage from "./KitsPage"
import LoansPage from "./LoansPage"
import ScanActions from "./ScanActions"

registerPage({ module: "loans", path: "loans", component: LoansPage, titleKey: "sidebar.loans", sidebar: { icon: HandCoinsIcon } })
registerPage({ module: "loans", path: "loans/calendar", component: CalendarPage, titleKey: "sidebar.loans" })
registerPage({ module: "loans", path: "loans/kits", component: KitsPage, titleKey: "sidebar.loans" })
registerPage({ module: "loans", path: "loans/checklists", component: ChecklistsPage, titleKey: "sidebar.loans", action: "admin" })
registerSlot("entry-details", "loans", EntryNotesCard)
registerSlot("entry-details", "loans", EntryProblemsCard)
registerSlot("scan-actions", "loans", ScanActions)
