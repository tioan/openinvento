const QUANTITY_CHANGED_EVENT = "openinvento:article-quantity-changed"

type QuantityChange = { article: string; quantity: number }

/**
 * Tells an open article page that a module has changed the quantity on the server. The page sends
 * the quantity with everything else when it is saved, so an old one would undo the change.
 */
export function announceArticleQuantity(change: QuantityChange) {
  window.dispatchEvent(new CustomEvent<QuantityChange>(QUANTITY_CHANGED_EVENT, { detail: change }))
}

/** Returns a function that stops listening. */
export function subscribeToArticleQuantity(listener: (change: QuantityChange) => void) {
  const handle = (event: Event) => listener((event as CustomEvent<QuantityChange>).detail)
  window.addEventListener(QUANTITY_CHANGED_EVENT, handle)
  return () => window.removeEventListener(QUANTITY_CHANGED_EVENT, handle)
}
