import { useEffect, useEffectEvent, useState, type DragEvent, type RefObject } from "react"

const hasFiles = (transfer: DataTransfer | null) => transfer?.types.includes("Files") ?? false

/** Lets people drop files on an element: spread `props` on it, and show with `dragging` that it takes them. */
export function useDroppedFiles(onFiles: (files: File[]) => void, disabled = false) {
  const [dragging, setDragging] = useState(false)

  // A file that misses the element would replace the page, and with it everything that isn't saved.
  useEffect(() => {
    const ignore = (event: globalThis.DragEvent) => {
      const onFileInput = event.target instanceof HTMLInputElement && event.target.type === "file"
      if (event.defaultPrevented || onFileInput || !event.dataTransfer || !hasFiles(event.dataTransfer)) return
      event.preventDefault()
      event.dataTransfer.dropEffect = "none"
    }
    window.addEventListener("dragover", ignore)
    window.addEventListener("drop", ignore)
    return () => {
      window.removeEventListener("dragover", ignore)
      window.removeEventListener("drop", ignore)
    }
  }, [])

  const props = {
    onDragOver: (event: DragEvent) => {
      if (disabled || !hasFiles(event.dataTransfer)) return
      event.preventDefault()
      event.dataTransfer.dropEffect = "copy"
      setDragging(true)
    },
    onDragLeave: (event: DragEvent) => {
      if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false)
    },
    onDrop: (event: DragEvent) => {
      setDragging(false)
      if (disabled || !hasFiles(event.dataTransfer)) return
      event.preventDefault()
      onFiles(Array.from(event.dataTransfer.files))
    },
  }
  return { dragging, props }
}

/**
 * Takes files that are pasted anywhere on the page, unless the paste is meant for a text field or a dialog.
 * `inside` tells whether the focus was in the element.
 */
export function usePastedFiles(element: RefObject<HTMLElement | null>, onFiles: (files: File[], inside: boolean) => void) {
  const paste = useEffectEvent((event: ClipboardEvent) => {
    const files = Array.from(event.clipboardData?.files ?? [])
    if (files.length === 0 || document.querySelector("[role=dialog]")) return
    const target = event.target instanceof Element ? event.target : null
    // Office programs put a picture of copied text on the clipboard as well.
    if (target?.closest("input, textarea, select, [contenteditable=true]") && event.clipboardData?.types.includes("text/plain")) return
    onFiles(files, Boolean(target && element.current?.contains(target)))
  })
  useEffect(() => {
    const listener = (event: ClipboardEvent) => paste(event)
    document.addEventListener("paste", listener)
    return () => document.removeEventListener("paste", listener)
  }, [])
}
