import { BookMinusIcon, LibraryBigIcon } from "lucide-react"

import { registerListAction, registerPage, registerPublicPage, registerSlot } from "@/slots/slot-manager"

import AddSelectedDialog from "./AddSelectedDialog"
import CollectionOwnersPage from "./CollectionOwnersPage"
import CollectionPage from "./CollectionPage"
import CollectionSettingsPage from "./CollectionSettingsPage"
import CollectionsCard from "./CollectionsCard"
import CollectionsPage from "./CollectionsPage"
import PublicCollectionPage from "./PublicCollectionPage"
import PublicRequestPage from "./PublicRequestPage"
import RemoveSelectedDialog from "./RemoveSelectedDialog"

registerPage({
  module: "collections",
  path: "collections",
  component: CollectionsPage,
  titleKey: "modules.collections.name",
  sidebar: { icon: LibraryBigIcon },
})
// The fixed path goes before the one with a parameter, whatever the order here.
registerPage({
  module: "collections",
  path: "collections/owners",
  component: CollectionOwnersPage,
  titleKey: "modules.collections.name",
})
registerPage({
  module: "collections",
  path: "collections/:collectionId",
  component: CollectionPage,
  titleKey: "modules.collections.name",
})
registerPage({
  module: "collections",
  path: "collections/:collectionId/settings",
  component: CollectionSettingsPage,
  titleKey: "modules.collections.name",
})
registerPublicPage({ module: "collections", path: ":token", component: PublicCollectionPage })
registerPublicPage({ module: "collections", path: "requests/:token", component: PublicRequestPage })
registerSlot("entry-details", "collections", CollectionsCard)
registerListAction({
  module: "collections",
  id: "add",
  labelKey: "collections.addSelected.title",
  icon: LibraryBigIcon,
  entryTypes: ["article", "box"],
  component: AddSelectedDialog,
})
registerListAction({
  module: "collections",
  id: "remove",
  labelKey: "collections.removeSelected.title",
  icon: BookMinusIcon,
  entryTypes: ["article", "box"],
  component: RemoveSelectedDialog,
})
