import { useEffect, useRef, useState } from "react"

import type { PrintActionProps } from "@/slots/slot-manager"

import SelectionPrint from "./SelectionPrint"
import { usePrinters } from "./use-printers"

/**
 * Above the label download on the code page, where the page chooses the label size and hands it over.
 * A printer prints on the tape it holds, so while one is chosen here the page shows that size: the layouts
 * and the preview are the ones of the label that comes out. "Only download" leaves the choice to the page.
 */
export default function CodePagePrint({ entryUuids, inventoryUuid, options, onMediaChange, onPrinted }: PrintActionProps) {
  const printers = usePrinters(inventoryUuid)
  // The size of the printer that is chosen in SelectionPrint, null while it only downloads.
  const [printerMedia, setPrinterMedia] = useState<string | null>(null)
  const { media: pageMedia, ...rest } = options

  // The page hands over a new function with every change, so the newest one is kept and isn't a reason to run again.
  const choose = useRef(onMediaChange)
  useEffect(() => { choose.current = onMediaChange })
  useEffect(() => {
    if (printerMedia && printerMedia !== pageMedia) choose.current(printerMedia)
  }, [printerMedia, pageMedia])

  if (!printers || printers.printers.length === 0) return null
  // New for another inventory, so the printer that was used there last is chosen.
  return <SelectionPrint key={inventoryUuid} entryUuids={entryUuids} inventoryUuid={inventoryUuid} options={rest} onMediaChange={setPrinterMedia} onPrinted={onPrinted} printers={printers} />
}
