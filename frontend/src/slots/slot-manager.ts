import type { ComponentType } from "react"
import type { LucideIcon } from "lucide-react"

import type { CodeLookupMatch, CodeLabelOptions, InventoryAction } from "@/utils/api/inventory"
import type { ModuleUse } from "@/utils/api/modules"

// Frontend slots: places in core pages where optional modules can show their own components.
// A module registers its components in frontend/modules/<name>/index.ts; <Slot> renders the ones
// whose module is enabled on this instance and lists the matching "uses" value in its module.json.
// registerEntryAction() adds a button to the action bar of an entry, if the module lists "entry-actions".
// A module can also register whole pages with registerPage(); they get a route below /app and,
// optionally, an entry in the sidebar, if the module lists "page". registerPublicPage() does the same
// for pages below /public, which open without signing in.

export type EntryType = "article" | "box" | "shelf" | "area"

/** An action of a module that is kept for the codes after it. */
export type KeptModuleAction = {
  module: string
  /** What the scanner shows while it is kept, translated, like "Each scan: lend". */
  label: string
  /** What the module needs to do the same again. */
  values: unknown
}

/** What a module did with a scanned entry. */
export type ScanActionResult = {
  /** Translated, for the list of what was done. */
  text: string
  undo?: () => Promise<unknown>
  /** Set if the same can be done with the next codes. Only used while the person keeps actions. */
  kept?: KeptModuleAction
}

export type ScanActionProps = {
  entry: CodeLookupMatch
  /** Something else is being done with the entry. */
  busy: boolean
  /** Whether what is chosen now is also done with the codes after it. */
  keep: boolean
  onDone: (result: ScanActionResult) => void
  /**
   * Only for a kept action. The component does it at once and shows nothing but the questions it can't do without.
   * It always ends with onDone or onStop: "cancelled" by the person, "unsuitable" if the entry is none for this
   * action, so that the scanner asks what to do with it, or an error.
   */
  repeat?: { values: unknown; onStop: (reason: "cancelled" | "unsuitable" | { error: string }) => void }
}

export type PrintActionProps = {
  /** The entries selected on the code page, or the one of the label dialog: one label for each, in this order. They belong to the inventory. */
  entryUuids: string[]
  inventoryUuid: string
  /** What is chosen on the page, as the label download sends it. */
  options: Pick<CodeLabelOptions, "media" | "layout" | "name" | "content" | "grouping">
  /**
   * A printer has one label size in it. This chooses that size on the page, so the layouts and the preview
   * are the ones of the label that comes out.
   */
  onMediaChange: (media: string) => void
  /** Printing may have created label codes, so the page loads the entries again. */
  onPrinted: () => void
}

/**
 * Only in this fork. Upstream's print-actions slot is the code page and the label dialog of an entry. This one is for
 * the other places that print labels: the dialog for the contents of a box, shelf or area, and labels printed in advance.
 * A module needs the same "uses" value for both.
 */
export type MorePrintActionProps = {
  /** One label for each of these entries, in this order. They all belong to the inventory. Empty with batch. */
  entryUuids: string[]
  /**
   * Labels printed in advance: the codes of this batch that belong to nothing yet, each once.
   * modules/contract.py has the name print-label-batches for it.
   */
  batch?: { uuid: string; unassigned: number }
  inventoryUuid: string
  /** What is chosen in the dialog, for the contents of a box, shelf or area (that one sets contents) or for a batch. */
  options: Pick<CodeLabelOptions, "layout" | "name" | "content" | "grouping" | "contents">
  /**
   * A printer decides the label size: while a component names one, the dialog uses its layouts
   * and offers no other size. null gives the choice back.
   */
  onMediaChange?: (media: string | null) => void
  /** Printing may have created label codes, so the page loads the entries again. */
  onPrinted?: () => void
}

/** The props each slot passes to its components. */
export interface SlotProps {
  /** Below the details of an entry: the pages of articles, boxes, shelves and areas. */
  "entry-details": { entryUuid: string; entryType: EntryType }
  /** On the dashboard below its numbers, for the inventory that is selected. */
  dashboard: { inventoryUuid: string }
  /** Buttons for an entry whose label was scanned: in the sheet of the scanner and on top of the page of the entry. */
  "scan-actions": ScanActionProps
  /** Ways to print labels on a printer: above the label download on the code page and in the label dialog of an entry. */
  "print-actions": PrintActionProps
  /** Only in this fork, see MorePrintActionProps: in the dialogs for contents and for labels in advance. */
  "more-print-actions": MorePrintActionProps
}

export type SlotName = keyof SlotProps

/** The "uses" value a module needs in its module.json to show components in a slot. */
export const SLOT_USES: Record<SlotName, ModuleUse> = {
  "entry-details": "entry-card",
  dashboard: "dashboard-card",
  "scan-actions": "scan-actions",
  "print-actions": "print-actions",
  "more-print-actions": "print-actions",
}

export type SlotRegistration<N extends SlotName> = { module: string; component: ComponentType<SlotProps[N]> }

// Each slot has components with its own props, so each has a list of its own type.
const registry: { [N in SlotName]?: SlotRegistration<N>[] } = {}

/**
 * Registers a component of a module for a slot. It is only shown while the module is enabled and
 * lists the slot's "uses" value (SLOT_USES) in its module.json.
 */
export function registerSlot<N extends SlotName>(name: N, module: string, component: ComponentType<SlotProps[N]>) {
  const registrations: SlotRegistration<N>[] = registry[name] ?? []
  if (!registrations.some((registration) => registration.module === module && registration.component === component)) {
    registrations.push({ module, component })
  }
  registry[name] = registrations as (typeof registry)[N]
}

export function getSlotRegistrations<N extends SlotName>(name: N): SlotRegistration<N>[] {
  return registry[name] ?? []
}

export interface EntryActionProps {
  entryUuid: string
  entryType: EntryType
  inventoryUuid: string
  onClose: () => void
}

/** A button of a module in the action bar of an entry, shown while the module is enabled and lists "entry-actions". */
export interface EntryActionRegistration {
  module: string
  /** Tells the actions of one module apart. */
  name: string
  /** Translation key: the tooltip of the icon, and the text in the list behind "…". */
  labelKey: string
  icon: LucideIcon
  /** The pages with the button; without it all that have an action bar: article, box, shelf and area. */
  entryTypes?: EntryType[]
  /** What the role of the user has to allow in the inventory of the entry. Without it, "edit". */
  action?: InventoryAction
  /** Rendered from the click until it calls onClose, usually a dialog. */
  component: ComponentType<EntryActionProps>
}

const entryActions: EntryActionRegistration[] = []

/** Registers a button of a module for the action bar on the article, box, shelf and area pages. */
export function registerEntryAction(action: EntryActionRegistration) {
  if (entryActions.some(({ module, name }) => module === action.module && name === action.name)) {
    console.error(`Module "${action.module}" can't register the entry action "${action.name}" twice.`)
    return
  }
  entryActions.push(action)
}

export function getEntryActionRegistrations(entryType: EntryType): EntryActionRegistration[] {
  return entryActions.filter(({ entryTypes }) => !entryTypes || entryTypes.includes(entryType))
}

/** A page of a module, shown below /app/<path> while the module is enabled and lists "page". */
export interface PageRegistration {
  module: string
  /** Path below /app without a leading slash, e.g. "loans". */
  path: string
  component: ComponentType
  /** Translation key of the page title, shown in the header and as the sidebar label. */
  titleKey: string
  /** With an icon, the page gets an entry in the main sidebar menu. */
  sidebar?: { icon: ComponentType }
  /** What the role of the user has to allow in the selected inventory. Without it, every member sees the page. */
  action?: InventoryAction
}

export interface SettingPageProps { inventoryUuid: string }
export interface SettingPageRegistration {
  module: string
  path: string
  component: ComponentType<SettingPageProps>
  titleKey: string
  descriptionKey: string
  icon: LucideIcon
  /** What the role of the user has to allow in the inventory to be shown the page. Without it, "admin". */
  action?: InventoryAction
}

/** A page in the personal settings. Its component gets no props. */
export type UserSettingPageRegistration = Omit<SettingPageRegistration, "component"> & { component: ComponentType }

export type ListActionEntry = { uuid: string; name: string; type: EntryType }

/** How many entries an action changed, and how many already were as wanted. */
export type ListActionResult = { changed: number; unchanged: number }

export type ListActionProps = {
  entries: ListActionEntry[]
  onClose: (done: boolean, result?: ListActionResult) => void
  /** Takes entries out of the selection, for example those the server refuses. */
  onDeselect: (uuids: string[]) => void
}

/** An action for the entries that somebody selected in a list, as a button in the bar of the selection. */
export interface ListActionRegistration {
  module: string
  /** Unique within the module. */
  id: string
  /** The translation key of the button. */
  labelKey: string
  icon: LucideIcon
  /** Only entries of these types can be selected for it. */
  entryTypes: EntryType[]
  /** What the role of the user has to allow. Without it, "edit". */
  action?: InventoryAction
  /**
   * Rendered when the button is clicked, usually a dialog. onClose(true) also ends the selection,
   * onClose(false) keeps it, and with a result the bar says what changed. An action that changes entries
   * dispatches "openinvento:inventory-moved", so that the list loads them again.
   */
  component: ComponentType<ListActionProps>
}

const pages: PageRegistration[] = []
const listActions: ListActionRegistration[] = []
const settingPages: SettingPageRegistration[] = []
const userSettingPages: UserSettingPageRegistration[] = []
const corePaths = new Set<string>()

// Lowercase, because React Router matches paths without regard to case.
const firstSegment = (path: string) => path.split("/")[0].toLowerCase()

/** Registers a page of a module. A second registration for a path that is already taken is ignored. */
export function registerPage(page: PageRegistration) {
  const existing = pages.find((registered) => registered.path === page.path)
  if (existing) {
    if (existing.module !== page.module || existing.component !== page.component) {
      console.error(`Module "${page.module}" can't register the page "${page.path}": module "${existing.module}" already uses it.`)
    }
    return
  }
  pages.push(page)
  if (corePaths.has(firstSegment(page.path))) reportCorePath(page)
}

function reportCorePath(page: PageRegistration) {
  console.error(`Module "${page.module}" can't register the page "${page.path}": a core page uses this path.`)
}

/** Called with the paths of the core pages below /app, so a module page can't take one of them over. */
export function reserveCorePaths(paths: (string | undefined)[]) {
  for (const path of paths) if (path) corePaths.add(firstSegment(path))
  for (const page of pages) {
    if (corePaths.has(firstSegment(page.path))) reportCorePath(page)
  }
}

/** The registered module pages, without those whose path belongs to a core page. */
export function getPageRegistrations(): PageRegistration[] {
  return pages.filter((page) => !corePaths.has(firstSegment(page.path)))
}

/** The module page whose route matches a path below /app, e.g. "/app/loans", or undefined. */
export function findPageRegistration(pathname: string): PageRegistration | undefined {
  const segment = firstSegment(pathname.replace(/^\/app\/?/, ""))
  return getPageRegistrations().find((page) => firstSegment(page.path) === segment)
}

/** Registers a per-inventory settings page owned by a module. */
export function registerSettingPage(page: SettingPageRegistration) {
  if (settingPages.some((registered) => registered.path === page.path)) {
    console.error(`Module "${page.module}" can't register the setting page "${page.path}": that path is already taken.`)
    return
  }
  settingPages.push(page)
}

export function getSettingPageRegistrations() { return settingPages }

/** Registers a page of a module in the personal settings of each user. */
export function registerUserSettingPage(page: UserSettingPageRegistration) {
  if (userSettingPages.some((registered) => registered.path === page.path)) {
    console.error(`Module "${page.module}" can't register the user setting page "${page.path}": that path is already taken.`)
    return
  }
  userSettingPages.push(page)
}

export function getUserSettingPageRegistrations() { return userSettingPages }

/**
 * A page of a module for people who aren't signed in, at /public/<module>/<path>.
 *
 * As with scan handlers, the frontend can't ask which modules are enabled: the page asks its module's
 * public API, which answers 404 while the module is disabled, and the module has to list "public-page"
 * in its module.json.
 */
export interface PublicPageRegistration {
  module: string
  /** Path below /public/<module> without a leading slash, e.g. ":token". */
  path: string
  component: ComponentType
}

const publicPages: PublicPageRegistration[] = []

/** Registers a public page of a module. A second registration for the same path is ignored. */
export function registerPublicPage(page: PublicPageRegistration) {
  if (publicPages.some((registered) => registered.module === page.module && registered.path === page.path)) return
  publicPages.push(page)
}

export function getPublicPageRegistrations(): PublicPageRegistration[] {
  return publicPages
}

/** Registers an action for selected entries. The module lists "list-actions" in its module.json. */
export function registerListAction(action: ListActionRegistration) {
  if (listActions.some(({ module, id }) => module === action.module && id === action.id)) {
    console.error(`Module "${action.module}" can't register the list action "${action.id}": it already has one with that ID.`)
    return
  }
  listActions.push(action)
}

export function getListActionRegistrations() { return listActions }

/**
 * Handles the scan routes /i/<code> and /i/<inventory>/<identifier>, whose URLs are printed on labels,
 * before the login: for example a public page for visitors who aren't signed in. When it doesn't
 * handle a scan, the component renders <SessionGuard mode="protected" />, so the scan goes on to
 * the entry or the login as without it.
 *
 * Visitors aren't signed in, so the frontend can't ask which modules are enabled: the handler asks
 * its module's public API, which answers 404 while the module is disabled. The module has to list
 * "public-page" in its module.json, which the backend's system check enforces for that API.
 */
export type ScanHandler = { module: string; component: ComponentType }

let scanHandler: ScanHandler | null = null

/** Registers the scan handler of a module. Only one module can have one. */
export function registerScanHandler(module: string, component: ComponentType) {
  if (scanHandler && (scanHandler.module !== module || scanHandler.component !== component)) {
    console.error(`Module "${module}" can't handle scans: module "${scanHandler.module}" already does.`)
    return
  }
  scanHandler = { module, component }
}

export function getScanHandler(): ScanHandler | null {
  return scanHandler
}

/** An offer of another module for an entry that a public page shows, see backend/modules/public_offers.py. */
export interface PublicOfferProps {
  // The name of the entry or kit.
  name: string
  /** What all offers on the page have in common, and this offer, as the module's backend sent them. */
  page: unknown
  offer: unknown
  // Asks for a single line, for a table. A component that doesn't know it shows what it always shows.
  compact?: boolean
}

export type PublicOfferView = { module: string; component: ComponentType<PublicOfferProps> }

let publicOfferView: PublicOfferView | null = null

/** Registers the component that shows offers on public pages of other modules. Only one module can have one. */
export function registerPublicOffer(module: string, component: ComponentType<PublicOfferProps>) {
  if (publicOfferView && (publicOfferView.module !== module || publicOfferView.component !== component)) {
    console.error(`Module "${module}" can't show offers: module "${publicOfferView.module}" already does.`)
    return
  }
  publicOfferView = { module, component }
}

/** The backend only sends offers while their module is enabled, so there is nothing to check here. */
export function getPublicOfferView(): PublicOfferView | null {
  return publicOfferView
}
