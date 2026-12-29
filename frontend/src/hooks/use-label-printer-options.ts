import { useEffect, useState } from "react"

import { inventoryApi, type LabelOptions } from "@/utils/api/inventory"

// The tapes the server renders labels for. Null until they are loaded, and when there are none: the page then offers only the PDF.
// A dialog passes whether it is open, so that the page around it doesn't load them for nothing.
export function useLabelPrinterOptions(wanted = true) {
	const [labelOptions, setLabelOptions] = useState<LabelOptions | null>(null)
	useEffect(() => {
		if (!wanted) return
		inventoryApi.getLabelPrinterOptions().then(setLabelOptions).catch(() => setLabelOptions(null))
	}, [wanted])
	return labelOptions
}
