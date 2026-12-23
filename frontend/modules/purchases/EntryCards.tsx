import { useState } from "react"

import type { SlotProps } from "@/slots/slot-manager"

import EntryValueCard from "./EntryValueCard"
import PurchasesCard from "./PurchasesCard"

/** In the entry-details slot: the purchases of an article, and what an entry with everything in it is worth. */
export default function EntryCards({ entryUuid, entryType }: SlotProps["entry-details"]) {
  // Counts the purchases that were recorded here, each of which can change the value.
  const [recorded, setRecorded] = useState(0)
  // Entry pages stay mounted when navigating to another entry; new cards keep one entry's state off the next.
  return (
    <>
      {entryType === "article" && <PurchasesCard key={entryUuid} entryUuid={entryUuid} onRecorded={() => setRecorded((count) => count + 1)} />}
      <EntryValueCard key={`value-${entryUuid}`} entryUuid={entryUuid} recorded={recorded} />
    </>
  )
}
