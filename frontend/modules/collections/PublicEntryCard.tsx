import { useTranslation } from "react-i18next"
import { DoorOpenIcon, ImageIcon, PackageOpenIcon } from "lucide-react"

import CardPhotos from "@/components/filtered-list/CardPhotos"
import { VisitorNote } from "@/components/notes"
import { getPublicOfferView } from "@/slots/slot-manager"

import type { PublicCollectionEntry, PublicOffer } from "./api"
import Availability from "./Availability"
import { CountedName } from "./Pieces"
import RequestButton, { type Requesting } from "./RequestButton"
import { kitContents } from "./request-items"

type PublicEntryCardProps = {
  entry: PublicOffer
  // The entry itself, or the ones of a kit that are on the page.
  entries: PublicCollectionEntry[]
  // What the offers of the page have in common, missing while none are shown.
  offers: object | null
  // Where it is, as far as the owner released it.
  room: string
  // Missing while visitors can't ask to borrow entries.
  requesting?: Requesting
}

/** One entry or kit on the public page of a collection. */
export default function PublicEntryCard({ entry, entries, offers, room, requesting }: PublicEntryCardProps) {
  const { t, i18n } = useTranslation()
  const PlaceholderIcon = entry.items ? PackageOpenIcon : ImageIcon
  const OfferView = getPublicOfferView()?.component
  return (
    <li className="flex flex-col overflow-hidden rounded-xl border bg-card text-card-foreground">
      <CardPhotos
        name={entry.name} articles={entries} aspect="aspect-square"
        placeholder={<div className="flex aspect-square w-full items-center justify-center bg-muted/40"><PlaceholderIcon className="size-8 text-muted-foreground" /></div>}
      />
      <div className="grid gap-1 p-3">
        <p className="font-medium break-words"><CountedName name={entry.name} entries={[entry]} /></p>
        {entry.items && <p className="text-sm break-words text-muted-foreground">{t("collections.kits.contents", { items: kitContents(i18n.language, entry.items) })}</p>}
        {room && <p className="flex items-center gap-1.5 text-sm text-muted-foreground"><DoorOpenIcon className="size-4 shrink-0" />{room}</p>}
        {entry.availability && <p className="text-sm"><Availability status={entry.availability} /></p>}
        <VisitorNote clamp className="text-sm" text={entry.note} />
      </div>
      {requesting && <div className="mt-auto p-3 pt-0"><RequestButton name={entry.name} requesting={requesting} className="w-full" /></div>}
      {OfferView && offers && entry.offer && <OfferView name={entry.name} page={offers} offer={entry.offer} />}
    </li>
  )
}
