// The icons an article can have, kept apart from the picker so the component file exports only components.
import * as LucideIcons from "lucide-react"
import type { LucideIcon } from "lucide-react"

// lucide-react also exports helpers such as LucideProvider and `icons`. Only an icon has a displayName.
const iconMap = new Map(
  Object.entries(LucideIcons as unknown as Record<string, LucideIcon>).filter(([, value]) => typeof value.displayName === "string"),
)

// Every icon is exported under several names (Camera, CameraIcon, LucideCamera; Home for House).
// The picker offers it once, under its own name, and also finds it by its former names.
const searchNames = new Map<LucideIcon, string>()
for (const [name, icon] of iconMap) {
  if (name.startsWith("Lucide") || name.endsWith("Icon")) continue
  searchNames.set(icon, `${searchNames.get(icon) ?? ""} ${name.toLowerCase()}`)
}

export const articleIconOptions = [...searchNames]
  .map(([icon, names]) => ({ name: icon.displayName!, names, icon }))
  .sort((left, right) => left.name.localeCompare(right.name))

/** The icon behind a stored name, which may be any of the names lucide-react has for it. */
export function findArticleIcon(name: string | null | undefined): LucideIcon | undefined {
  return name ? iconMap.get(name) : undefined
}

export function getArticleIcon(name: string | null | undefined): LucideIcon {
  return findArticleIcon(name) ?? LucideIcons.Package
}
