/** Saves a file under this name. */
export function saveFile(file: Blob, filename: string) {
  const url = URL.createObjectURL(file)
  const link = document.createElement("a")
  link.href = url
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

// Opens a PDF in a new tab, or downloads it where the browser blocks tabs that open after a request.
export function openPdf(pdf: Blob, filename: string) {
  const url = URL.createObjectURL(pdf)
  if (!window.open(url, "_blank")) saveFile(pdf, filename)
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
