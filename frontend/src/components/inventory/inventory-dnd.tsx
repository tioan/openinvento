import {
  DragDropProvider,
  useDragDropManager,
  useDraggable,
  useDroppable,
  type DragEndEvent,
} from "@dnd-kit/react"
import { Feedback, PointerActivationConstraints, PointerSensor } from "@dnd-kit/dom"
import { useCallback, useEffect, useState, type ReactNode } from "react"
import { useLocation } from "react-router"
import { useTranslation } from "react-i18next"
import type { Box, Shelf } from "@/utils/api/inventory"
import { inventoryApi, type Article } from "@/utils/api/inventory"
import type { InventoryDndItem, InventoryDndTarget } from "@/utils/inventory-move"
import { moveInventoryItem } from "@/utils/inventory-move"
import { isBoxWithin } from "@/utils/boxes"
import { useCan } from "@/hooks/use-can"
import { useIsSelecting } from "@/hooks/use-entry-selection"

type InventoryDragData = {
  inventoryItem: InventoryDndItem
  /** Can't be dragged at the moment. */
  stays: boolean
}

type InventoryDropData = {
  inventoryTarget?: InventoryDndTarget
}

function isInteractiveElement(target: EventTarget | null) {
  return target instanceof Element && Boolean(
    target.closest("button, a, input, select, textarea, [contenteditable='true']"),
  )
}

export function InventoryDropTarget({
  target,
  children,
  className = "",
}: {
  target?: InventoryDndTarget
  children: ReactNode
  className?: string
}) {
  const { isDropTarget, ref } = useDroppable<InventoryDropData>({
    id: target ? `target:${target.kind}:${target.id}` : "target:disabled",
    data: target ? { inventoryTarget: target } : {},
    disabled: !target,
    collisionPriority: target?.kind === "box" ? 3 : target?.kind === "shelf" ? 2 : 1,
  })

  return (
    <div
      ref={ref}
      className={`${className}${isDropTarget ? " ring-2 ring-primary bg-primary/10" : ""}`}
    >
      {children}
    </div>
  )
}

export function InventoryDraggable({
  item,
  children,
}: {
  item: InventoryDndItem
  children: ReactNode
}) {
  const canEdit = useCan("edit")
  const isSelecting = useIsSelecting()
  const manager = useDragDropManager()
  const { ref, isDragging } = useDraggable<InventoryDragData>({
    id: `item:${item.kind}:${item.id}`,
    // Not disabled while selecting: that would also mark the checkbox and everything else inside as disabled.
    data: { inventoryItem: item, stays: isSelecting },
    disabled: !canEdit,
  })

  // A touch hold picks the entry up before it starts the selection.
  useEffect(() => {
    if (isSelecting && isDragging) void manager?.actions.stop({ canceled: true })
  }, [isSelecting, isDragging, manager])

  return (
    <div
      ref={canEdit ? ref : undefined}
      data-inventory-item={`${item.kind}:${item.id}`}
      className={`relative${isDragging ? " opacity-50" : ""}`}
    >
      {children}
    </div>
  )
}

function handleDragEnd(
  event: DragEndEvent,
  onMove: (item: InventoryDndItem, target: InventoryDndTarget) => void,
) {
  if (event.canceled) return

  const source = event.operation.source?.data as InventoryDragData | undefined
  const target = event.operation.target?.data as InventoryDropData | undefined
  if (source?.inventoryItem && target?.inventoryTarget) {
    onMove(source.inventoryItem, target.inventoryTarget)
  }
}

export function InventoryDndProvider({
  children,
  onMove,
}: {
  children: ReactNode
  onMove: (item: InventoryDndItem, target: InventoryDndTarget) => void
}) {
  const onDragEnd = useCallback(
    (event: DragEndEvent) => handleDragEnd(event, onMove),
    [onMove],
  )

  return (
    <DragDropProvider
      plugins={(defaults) => [
        ...defaults,
        Feedback.configure({ dropAnimation: null }),
      ]}
      sensors={(defaults) => defaults.map((sensor) => (
        sensor === PointerSensor
          ? PointerSensor.configure({
              activationConstraints: [
                // Delay activation to avoid accidental drags when clicking on interactive elements
                new PointerActivationConstraints.Delay({ value: 250, tolerance: 8 }),
              ],
              preventActivation: (event, source) => {
                if (isInteractiveElement(event.target)) return true
                const nearestDraggable = event.target instanceof Element
                  ? event.target.closest<HTMLElement>("[data-inventory-item]")
                  : null
                return Boolean(
                  nearestDraggable &&
                  nearestDraggable.dataset.inventoryItem !== `${source.data.inventoryItem?.kind}:${source.data.inventoryItem?.id}`,
                )
              },
            })
          : sensor
      ))}
      onBeforeDragStart={(event) => {
        if ((event.operation.source?.data as InventoryDragData | undefined)?.stays) event.preventDefault()
      }}
      onDragEnd={onDragEnd}
    >
      {children}
    </DragDropProvider>
  )
}

export function InventoryDndBoundary({ children }: { children: ReactNode }) {
  const location = useLocation()
  const { t } = useTranslation()
  const [shelves, setShelves] = useState<Shelf[]>([])
  const [boxes, setBoxes] = useState<Box[]>([])
  const [articles, setArticles] = useState<Article[]>([])
  const [error, setError] = useState("")

  const load = useCallback(() => {
    const scopedRoute = location.pathname.match(/^\/app\/(?:areas|shelves|boxes)\/([^/]+)\/?$/)
    // Outside the page of an area, a shelf or a box there is nothing to drag. State is set only when the request settles.
    const entriesRequest = scopedRoute ? inventoryApi.listEntries({ within: scopedRoute[1] }) : Promise.resolve([])
    return entriesRequest.then((entries) => {
      setShelves(entries.filter((entry) => entry.type === "shelf") as Shelf[])
      setBoxes(entries.filter((entry) => entry.type === "box") as Box[])
      setArticles(entries.filter((entry) => entry.type === "article") as Article[])
    })
  }, [location.pathname])

  useEffect(() => {
    void load().catch(() => undefined)
    window.addEventListener("openinvento:inventory-moved", load)
    return () => window.removeEventListener("openinvento:inventory-moved", load)
  }, [load, location.pathname])

  const handleMove = useCallback(async (
    item: InventoryDndItem,
    target: InventoryDndTarget,
  ) => {
    setError("")
    const targetBox = target.kind === "box" ? boxes.find((box) => box.uuid === target.id) : undefined
    if (item.kind === "box" && targetBox && targetBox.uuid !== item.id && isBoxWithin(targetBox, item.id, boxes)) {
      setError(t("areas.detail.errors.moveIntoInnerBox"))
      return
    }
    try {
      await moveInventoryItem(item, target, { articles, boxes, shelves })
      window.dispatchEvent(new Event("openinvento:inventory-moved"))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("areas.detail.errors.move"))
    }
  }, [articles, boxes, shelves, t])

  return (
    <InventoryDndProvider onMove={(item, target) => void handleMove(item, target)}>
      {error && (
        <div
          role="alert"
          className="fixed bottom-4 right-4 z-50 rounded-lg bg-destructive px-4 py-3 text-sm text-destructive-foreground shadow-lg"
        >
          {error}
        </div>
      )}
      {children}
    </InventoryDndProvider>
  )
}
