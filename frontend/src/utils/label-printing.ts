// Printing tape labels straight from the browser to a Brother P-touch on USB (WebUSB).
// The server renders each label as a PNG in printer dots; the driver from thermal-label turns it
// into Brother raster commands. WebUSB only exists in Chromium browsers on https or localhost.

const TAPE_WIDTH_MM = 36

export type LabelPrintFailure = "unsupported" | "cancelled" | "noPrinter" | "printerError" | "wrongTape"

export class LabelPrintError extends Error {
	readonly reason: LabelPrintFailure
	readonly detail: string

	constructor(reason: LabelPrintFailure, detail = "") {
		super(detail || reason)
		this.reason = reason
		this.detail = detail
	}
}

export function canPrintOverUsb() {
	return window.isSecureContext && "usb" in navigator
}

async function decodePng(png: Blob) {
	const bitmap = await createImageBitmap(png)
	const canvas = document.createElement("canvas")
	canvas.width = bitmap.width
	canvas.height = bitmap.height
	const context = canvas.getContext("2d")
	if (!context) throw new Error("Canvas is not available.")
	context.drawImage(bitmap, 0, 0)
	const { data, width, height } = context.getImageData(0, 0, bitmap.width, bitmap.height)
	return { data: new Uint8Array(data.buffer), width, height }
}

// The browser asks which printer to use each time; it lists only Brother label printers.
async function connect() {
	// Loaded on demand, so the driver isn't part of the app bundle for everyone else.
	const driver = await import("@thermal-label/brother-ql-web")
	try {
		const printer = Object.values(await driver.requestPrinters({ transport: "usb" }))[0]
		if (!printer) throw new LabelPrintError("noPrinter")
		return printer
	} catch (error) {
		if (error instanceof DOMException && error.name === "NotFoundError") throw new LabelPrintError("cancelled")
		throw error
	}
}

/** Print the label PNGs one after another; each label is cut off on its own. */
export async function printLabelsOverUsb(labels: Blob[]) {
	if (!canPrintOverUsb()) throw new LabelPrintError("unsupported")
	const printer = await connect()
	try {
		const status = await printer.getStatus()
		if (status.errors.length) throw new LabelPrintError("printerError", status.errors.map((error) => error.message).join(", "))
		// The labels are drawn for 36 mm tape: on narrower tape the code would be cut off.
		const width = status.detectedMedia?.widthMm
		if (width !== TAPE_WIDTH_MM) throw new LabelPrintError("wrongTape", width ? String(width) : "")
		for (const label of labels) {
			// The PNG runs along the tape; the driver wants the tape width as image width and
			// doesn't turn it on its own for tape media.
			await printer.print(await decodePng(label), status.detectedMedia, { rotate: 270 })
		}
	} finally {
		await printer.close()
	}
}
