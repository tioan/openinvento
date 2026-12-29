import { DoorOpenIcon, ImageIcon } from "lucide-react"

import CardPhotos from "@/components/filtered-list/CardPhotos"
import { VisitorNote } from "@/components/notes"
import { getPublicOfferView } from "@/slots/slot-manager"

import type { PublicCollectionEntry, PublicOffer } from "./api"
import Availability from "./Availability"
import { CountedName, PieceName } from "./Pieces"
import RequestButton, { type Requesting } from "./RequestButton"
import { sharedNote } from "./grouping"
import { labelled } from "./request-items"

type PublicGroupCardProps = {
  // Identical entries, at least one.
  pieces: PublicCollectionEntry[]
  // What the offers of the page have in common, missing while none are shown.
  offers: object | null
  // Where one is, as far as the owner released it.
  roomOf: (piece: PublicCollectionEntry) => string
  // Missing while visitors can't ask to borrow entries.
  requesting?: (offer: PublicOffer) => Requesting
}

/** Identical entries on the public page of a collection: one card with a list of each. */
export default function PublicGroupCard({ pieces, offers, roomOf, requesting }: PublicGroupCardProps) {
  const OfferView = getPublicOfferView()?.component
  const [{ name }] = pieces
  // Said once if it is the same for all of them.
  const note = sharedNote(pieces)
  return (
    <li className="flex flex-col overflow-hidden rounded-xl border bg-card text-card-foreground">
      <CardPhotos
        name={name} articles={pieces} aspect="aspect-square"
        placeholder={<div className="flex aspect-square w-full items-center justify-center bg-muted/40"><ImageIcon className="size-8 text-muted-foreground" /></div>}
      />
      <div className="grid gap-1 p-3">
        <p className="font-medium break-words"><CountedName name={name} entries={pieces} /></p>
        <VisitorNote clamp className="text-sm" text={note ?? ""} />
      </div>
      <ul className="divide-y border-t">
        {pieces.map((piece) => {
          const room = roomOf(piece)
          return (
            <li key={piece.id} className="grid gap-1 p-3 text-sm">
              <p><PieceName entry={piece} /></p>
              {room && <p className="flex items-center gap-1.5 text-muted-foreground"><DoorOpenIcon className="size-4 shrink-0" />{room}</p>}
              {piece.availability && <p><Availability status={piece.availability} /></p>}
              {note === null && <VisitorNote clamp text={piece.note} />}
              {OfferView && offers && piece.offer && <OfferView name={labelled(piece)} page={offers} offer={piece.offer} compact />}
              {requesting && <RequestButton name={labelled(piece)} requesting={requesting(piece)} className="w-full" />}
            </li>
          )
        })}
      </ul>
    </li>
  )
}
