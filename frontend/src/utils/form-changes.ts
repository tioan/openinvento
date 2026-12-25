// A form only sends what was changed in it. Somebody else can have changed the rest since the page was loaded, for
// example the quantity by a sale, and saving would put the old values back.

// The server stores texts without spaces around them, and a text field has its own line breaks.
const plain = (value: unknown) => typeof value === "string" ? value.trim().replace(/\r\n?/g, "\n") : value ?? ""

export const isChanged = (value: unknown, loaded: unknown) => JSON.stringify(plain(value)) !== JSON.stringify(plain(loaded))

/** The values of a form that differ from what was loaded. */
export function changedOnly<T extends object>(values: T, loaded: { [Key in keyof T]?: unknown }) {
  return Object.fromEntries(
    Object.entries(values).filter(([key, value]) => isChanged(value, loaded[key as keyof T])),
  ) as Partial<T>
}

/** Where something is, if that was changed: the area, shelf and box only make sense together. */
export function changedLocation<T extends object>(location: T, loaded: { [Key in keyof T]?: unknown }): Partial<T> {
  return Object.keys(changedOnly(location, loaded)).length > 0 ? location : {}
}

/** The chosen tags as a list for the server, which replaces them all, if they were changed. */
export function changedTags(chosen: string[], loaded: { uuid: string }[] = []) {
  return isChanged([...chosen].sort(), loaded.map((tag) => tag.uuid).sort()) ? { tags: chosen } : {}
}
