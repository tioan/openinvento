import { useEffect, useState } from "react"
import { BookmarkIcon, MoreHorizontalIcon, PencilIcon, Trash2Icon, UsersIcon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link, useLocation } from "react-router"

import { askConfirm } from "@/components/confirm/confirm"
import { SavedFilterDialog } from "@/components/inventory/shared/SavedFilterDialog"
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import {
  SidebarGroup,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"
import { useCan } from "@/hooks/use-can"
import { inventoryApi, type SavedFilter } from "@/utils/api/inventory"
import { SAVED_FILTERS_CHANGED_EVENT, savedFilterPath } from "@/utils/saved-filters"

const sorted = (query: string) => {
  const params = new URLSearchParams(query)
  params.sort()
  return params.toString()
}

/** The saved filters of an inventory: one's own and those that others share. Nothing without any. */
export function NavSavedFilters({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const { isMobile } = useSidebar()
  const location = useLocation()
  const canEdit = useCan("edit", inventory)
  const [filters, setFilters] = useState<SavedFilter[]>([])
  const [edited, setEdited] = useState<SavedFilter | null>(null)

  useEffect(() => {
    let active = true
    const load = () => void inventoryApi.listSavedFilters(inventory).then(
      (found) => { if (active) setFilters(found) },
      () => { if (active) setFilters([]) },
    )
    load()
    window.addEventListener(SAVED_FILTERS_CHANGED_EVENT, load)
    return () => { active = false; window.removeEventListener(SAVED_FILTERS_CHANGED_EVENT, load) }
  }, [inventory])

  async function remove(saved: SavedFilter) {
    if (!await askConfirm({
      title: t("search.saved.deleteQuestion.title"),
      text: t("search.saved.deleteQuestion.text", { name: saved.name }),
      action: t("search.saved.delete"),
      destructive: true,
    })) return
    // If it fails, the list still has it afterwards.
    await inventoryApi.removeSavedFilter(saved.uuid).catch(() => undefined)
    window.dispatchEvent(new Event(SAVED_FILTERS_CHANGED_EVENT))
  }

  if (filters.length === 0) return null
  const current = location.pathname === "/app/search" ? sorted(location.search) : null
  return (
    <SidebarGroup className="group-data-[collapsible=icon]:hidden">
      <SidebarGroupLabel>{t("search.saved.heading")}</SidebarGroupLabel>
      <SidebarMenu>
        {filters.map((saved) => {
          const path = savedFilterPath(saved)
          const title = saved.is_own ? saved.name : t("search.saved.sharedBy", { name: saved.name, owner: saved.owner_name })
          return (
            <SidebarMenuItem key={saved.uuid}>
              <SidebarMenuButton isActive={current === sorted(path.slice(path.indexOf("?")))} render={<Link to={path} title={title} />}>
                {saved.is_shared ? <UsersIcon /> : <BookmarkIcon />}
                <span>{saved.name}</span>
              </SidebarMenuButton>
              {(saved.is_own || (saved.is_orphaned && canEdit)) && (
                <DropdownMenu>
                  <DropdownMenuTrigger render={<SidebarMenuAction showOnHover className="aria-expanded:bg-muted" />}>
                    <MoreHorizontalIcon />
                    <span className="sr-only">{t("search.saved.actions", { name: saved.name })}</span>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent className="w-56 rounded-lg" side={isMobile ? "bottom" : "right"} align={isMobile ? "end" : "start"}>
                    <DropdownMenuGroup>
                      {saved.is_own && (
                        <DropdownMenuItem onClick={() => setEdited(saved)}>
                          <PencilIcon className="text-muted-foreground" /><span>{t("search.saved.edit")}</span>
                        </DropdownMenuItem>
                      )}
                      <DropdownMenuItem variant="destructive" onClick={() => void remove(saved)}>
                        <Trash2Icon /><span>{t("search.saved.delete")}</span>
                      </DropdownMenuItem>
                    </DropdownMenuGroup>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </SidebarMenuItem>
          )
        })}
      </SidebarMenu>
      {edited && <SavedFilterDialog key={edited.uuid} saved={edited} onClose={() => setEdited(null)} />}
    </SidebarGroup>
  )
}
