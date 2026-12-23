import { LibraryBigIcon } from "lucide-react"

import { registerPage, registerPublicPage, registerSlot } from "@/slots/slot-manager"

import CollectionOwnersPage from "./CollectionOwnersPage"
import CollectionPage from "./CollectionPage"
import CollectionsCard from "./CollectionsCard"
import CollectionsPage from "./CollectionsPage"
import PublicCollectionPage from "./PublicCollectionPage"
import PublicRequestPage from "./PublicRequestPage"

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
registerPublicPage({ module: "collections", path: ":token", component: PublicCollectionPage })
registerPublicPage({ module: "collections", path: "requests/:token", component: PublicRequestPage })
registerSlot("entry-details", "collections", CollectionsCard)
