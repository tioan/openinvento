import { PrinterIcon } from "lucide-react"

import { registerPage, registerSettingPage, registerSlot } from "@/slots/slot-manager"

import CodePagePrint from "./CodePagePrint"
import LabelPrintersPage from "./LabelPrintersPage"
import PrintAction from "./PrintAction"
import PrinterSettingsPage from "./PrinterSettingsPage"
import { SETTINGS_PAGE } from "./settings"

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
registerSettingPage({
  module: "label_printers",
  path: SETTINGS_PAGE,
  component: PrinterSettingsPage,
  titleKey: "modules.label_printers.name",
  descriptionKey: "labelPrinters.setup.menuDescription",
  icon: PrinterIcon,
  // Whoever may print sees which printers there are. Only instance administrators change them.
  action: "edit",
})
