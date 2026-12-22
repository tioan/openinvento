import { HandCoinsIcon } from "lucide-react"

import { registerPage } from "@/slots/slot-manager"

import CalendarPage from "./CalendarPage"
import LoansPage from "./LoansPage"

registerPage({ module: "loans", path: "loans", component: LoansPage, titleKey: "sidebar.loans", sidebar: { icon: HandCoinsIcon } })
registerPage({ module: "loans", path: "loans/calendar", component: CalendarPage, titleKey: "sidebar.loans" })
