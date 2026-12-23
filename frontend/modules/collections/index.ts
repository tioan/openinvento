import { LibraryBigIcon } from "lucide-react"

import { registerListAction, registerPage, registerSlot } from "@/slots/slot-manager"

import AddSelectedDialog from "./AddSelectedDialog"
import CollectionPage from "./CollectionPage"
import CollectionsCard from "./CollectionsCard"
import CollectionsPage from "./CollectionsPage"

registerPage({
  module: "collections",
  path: "collections",
  component: CollectionsPage,
  titleKey: "modules.collections.name",
  sidebar: { icon: LibraryBigIcon },
})
registerPage({
  module: "collections",
  path: "collections/:collectionId",
  component: CollectionPage,
  titleKey: "modules.collections.name",
})
registerSlot("entry-details", "collections", CollectionsCard)
registerListAction({
  module: "collections",
  id: "add",
  labelKey: "collections.addSelected.title",
  icon: LibraryBigIcon,
  entryTypes: ["article", "box"],
  component: AddSelectedDialog,
})
