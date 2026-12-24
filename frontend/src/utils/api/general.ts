
import { fetchData } from "./base"
import type { Inventory } from "./inventory"

export type SidebarData = {
	user: { name: string; image: string | null }
	inventories: Inventory[]
	version: string
}

export function getSidebarData() {
	return fetchData<SidebarData>("/api/sidebar/")
}
