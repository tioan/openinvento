import { ClipboardCheckIcon } from "lucide-react"

import { registerPage } from "@/slots/slot-manager"

import StocktakePage from "./StocktakePage"
import StocktakesPage from "./StocktakesPage"

registerPage({
  module: "stocktake",
  path: "stocktake",
  component: StocktakesPage,
  titleKey: "modules.stocktake.name",
  sidebar: { icon: ClipboardCheckIcon },
})
registerPage({
  module: "stocktake",
  path: "stocktake/:stocktakeId",
  component: StocktakePage,
  titleKey: "modules.stocktake.name",
})
