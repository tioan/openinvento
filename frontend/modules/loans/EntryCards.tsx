import type { SlotProps } from "@/slots/slot-manager"

import EntryNotesCard from "./EntryNotesCard"
import EntryProblemsCard from "./EntryProblemsCard"

/** In the entry-details slot: the notes about lending an entry, and what was wrong when it came back. */
export default function EntryCards(props: SlotProps["entry-details"]) {
  // One component for the slot: it keys what it shows by module, so a module can't register two of them.
  return (
    <>
      <EntryNotesCard {...props} />
      <EntryProblemsCard entryUuid={props.entryUuid} />
    </>
  )
}
