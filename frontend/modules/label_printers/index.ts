import { PrinterIcon } from "lucide-react"

import { registerPage, registerSlot } from "@/slots/slot-manager"

import CodePagePrint from "./CodePagePrint"
import LabelPrintersPage from "./LabelPrintersPage"
import PrintAction from "./PrintAction"

registerSlot("print-actions", "label_printers", CodePagePrint)
registerSlot("more-print-actions", "label_printers", PrintAction)
registerPage({
  module: "label_printers",
  path: "label-printers",
  component: LabelPrintersPage,
  action: "edit",
  titleKey: "modules.label_printers.name",
  sidebar: { icon: PrinterIcon },
})
