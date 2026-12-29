import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, useSearchParams } from "react-router"
import { ArrowLeftIcon, CalendarSyncIcon, ChevronLeftIcon, ChevronRightIcon, MessageSquarePlusIcon, RotateCcwIcon } from "lucide-react"
import { cn } from "cn"

import { Avatar } from "@/components/avatar"
import Choice from "@/components/choice"
import { Button, buttonVariants } from "@/components/ui/button"
import { useAddressChoice } from "@/hooks/use-address-choice"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"

import { loansApi, type CalendarItem } from "./api"
import CalendarFeedDialog from "./CalendarFeedDialog"
import { addDays, addMonths, firstWeekday, formatDays, isDay, today, visibleDays } from "./dates"
import { addPhotos } from "./return-notes"
import { useChecklist } from "./use-checklist"

const VIEWS = ["month", "week"] as const

// How many items a day of the month view names before it only counts the rest.
const MONTH_ITEMS = 3

/** Loans and reservations of the selected inventory by month or week. */
export default function CalendarPage() {
  const { selectedInventoryUuid } = useSelectedInventory()
  const { t } = useTranslation()
  const [subscribing, setSubscribing] = useState(false)
  return (
    <BaseScreen
      title={t("loans.calendar.title")}
      description={t("loans.calendar.description")}
      actions={
        <div className="flex flex-wrap gap-2">
          <Link to="/app/loans" className={cn(buttonVariants({ variant: "outline" }))}><ArrowLeftIcon />{t("loans.title")}</Link>
          {selectedInventoryUuid && <Button type="button" variant="outline" onClick={() => setSubscribing(true)}><CalendarSyncIcon />{t("loans.feed.open")}</Button>}
        </div>
      }
    >
      {selectedInventoryUuid && <InventoryCalendar key={selectedInventoryUuid} inventory={selectedInventoryUuid} />}
      {subscribing && selectedInventoryUuid && <CalendarFeedDialog key={selectedInventoryUuid} inventory={selectedInventoryUuid} onClose={() => setSubscribing(false)} />}
    </BaseScreen>
  )
}

const itemKey = ({ kind, id, entry }: CalendarItem) => `${kind}-${id}-${entry}`

function itemClass(item: CalendarItem) {
  if (item.kind === "request") return "border-dashed border-muted-foreground/60 bg-background text-muted-foreground"
  if (item.kind === "reservation") return "border-dashed border-primary/60 bg-background"
  if (item.returned) return "border-transparent bg-muted text-muted-foreground"
  if (item.overdue) return "border-transparent bg-destructive/15 text-destructive"
  return "border-transparent bg-primary/15"
}

function itemName(item: CalendarItem) {
  return item.quantity > 1 ? `${item.entry_name} × ${item.quantity}` : item.entry_name
}

function InventoryCalendar({ inventory }: { inventory: string }) {
  const { t, i18n } = useTranslation()
  // The view and the chosen day are part of the address, so they are still there after a reload and on the way back.
  const [view, setView] = useAddressChoice("view", VIEWS, "month")
  const [params, setParams] = useSearchParams()
  const wanted = params.get("day") ?? ""
  // Without a day it is today, which needs no name in the address.
  const selected = isDay(wanted) ? wanted : today(inventory)
  const [items, setItems] = useState<CalendarItem[]>([])
  // Translated when shown, so a language change doesn't load the calendar again.
  const [errorKey, setErrorKey] = useState<string | null>(null)
  // Counts up to load the shown days again.
  const [reloads, setReloads] = useState(0)
  const [returning, setReturning] = useState(false)
  // Apart from the other errors, because the next successful load clears those.
  const [photosFailed, setPhotosFailed] = useState(false)
  const { withChecklist, dialog } = useChecklist()

  const days = visibleDays(selected, view, firstWeekday(i18n.language))
  const first = days[0]
  const last = days[days.length - 1]

  useEffect(() => {
    // A slow answer for days the user has already left is dropped.
    let active = true
    loansApi.calendar(inventory, first, last)
      .then((loaded) => { if (active) { setItems(loaded); setErrorKey(null) } })
      .catch(() => { if (active) setErrorKey("loans.errors.calendar") })
    return () => { active = false }
  }, [inventory, first, last, reloads])

  async function handleReturn({ id, entry }: CalendarItem, withNote: boolean) {
    setReturning(true)
    try {
      const returned = await withChecklist(
        "return", { entry }, "loans.errors.return",
        async (checklist, notes) => addPhotos([await loansApi.return(id, checklist, notes)], notes), withNote,
      )
      if (!returned) return
      setPhotosFailed(returned.failed)
      setReloads((count) => count + 1)
    } catch {
      setErrorKey("loans.errors.return")
    } finally {
      setReturning(false)
    }
  }

  function setSelected(day: string) {
    setParams((before) => {
      if (day === today(inventory)) before.delete("day")
      else before.set("day", day)
      return before
    }, { replace: true, preventScrollReset: true })
  }

  const step = (direction: 1 | -1) => setSelected(view === "month" ? addMonths(selected, direction) : addDays(selected, 7 * direction))
  const itemsOn = (day: string) => items.filter((item) => item.starts_on <= day && day <= item.last_day)
  const format = (day: string, options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(i18n.language, { ...options, timeZone: "UTC" }).format(new Date(day))
  const selectedItems = itemsOn(selected)

  return (
    <div className="flex w-full flex-col gap-6">
      {errorKey && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{t(errorKey)}</p>}
      {photosFailed && <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">{t("loans.errors.photos")}</p>}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Button type="button" variant="outline" size="icon" aria-label={t(`loans.calendar.previous.${view}`)} onClick={() => step(-1)}><ChevronLeftIcon /></Button>
          <Button type="button" variant="outline" size="icon" aria-label={t(`loans.calendar.next.${view}`)} onClick={() => step(1)}><ChevronRightIcon /></Button>
          <Button type="button" variant="outline" onClick={() => setSelected(today(inventory))}>{t("loans.calendar.today")}</Button>
        </div>
        <h2 className="order-first w-full text-lg font-semibold sm:order-none sm:w-auto" aria-live="polite">
          {view === "month" ? format(selected, { month: "long", year: "numeric" }) : formatDays(i18n.language, first, last)}
        </h2>
        <Choice label={t("loans.calendar.view")} options={VIEWS} value={view} textOf={(value) => t(`loans.calendar.${value}`)} onChange={setView} />
      </div>

      <div>
        <div className="grid grid-cols-7 text-center text-xs text-muted-foreground" aria-hidden="true">
          {days.slice(0, 7).map((day) => <span key={day} className="pb-2">{format(day, { weekday: "short" })}</span>)}
        </div>
        <div className="overflow-hidden rounded-xl border">
          {/* The frame draws the outer edges, so the last borders of the days move out of sight. */}
          <div className="-mr-px -mb-px grid grid-cols-7">
            {days.map((day) => {
              const dayItems = itemsOn(day)
              const shown = view === "month" ? dayItems.slice(0, MONTH_ITEMS) : dayItems
              return (
                <button
                  key={day}
                  type="button"
                  aria-pressed={day === selected}
                  aria-label={`${format(day, { dateStyle: "full" })}, ${t("loans.calendar.count", { count: dayItems.length })}`}
                  onClick={() => setSelected(day)}
                  className={cn(
                    "flex min-w-0 flex-col items-stretch gap-1 border-r border-b p-1 text-left outline-none hover:bg-muted/50 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset sm:p-1.5",
                    view === "month" ? "min-h-14 sm:min-h-28" : "min-h-20 sm:min-h-56",
                    day === selected && "bg-muted",
                    view === "month" && day.slice(0, 7) !== selected.slice(0, 7) && "text-muted-foreground/60",
                  )}
                >
                  <span className={cn("self-center text-xs sm:self-start", day === today(inventory) && "rounded-full bg-primary px-1.5 font-semibold text-primary-foreground")}>{format(day, { day: "numeric" })}</span>
                  {/* A phone has no room for names: dots there, the names are in the list of the chosen day. */}
                  <span className="flex flex-wrap justify-center gap-0.5 sm:hidden">
                    {dayItems.slice(0, 4).map((item) => <span key={itemKey(item)} className={cn("size-2 rounded-full border", item.kind === "reservation" ? "border-primary" : item.kind === "request" ? "border-dashed border-muted-foreground" : item.overdue ? "border-destructive bg-destructive" : item.returned ? "border-muted-foreground/40 bg-muted-foreground/40" : "border-primary bg-primary")} />)}
                    {dayItems.length > 4 && <span className="text-[0.625rem] leading-none">+</span>}
                  </span>
                  {shown.map((item) => (
                    <span key={itemKey(item)} className={cn("hidden truncate rounded border px-1 py-0.5 text-xs sm:block", itemClass(item))}>{itemName(item)}</span>
                  ))}
                  {dayItems.length > shown.length && <span className="hidden text-xs text-muted-foreground sm:block">{t("loans.calendar.more", { count: dayItems.length - shown.length })}</span>}
                </button>
              )
            })}
          </div>
        </div>
      </div>

      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold">{format(selected, { dateStyle: "full" })}</h2>
        {selectedItems.length === 0 ? (
          <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">{t("loans.calendar.empty")}</div>
        ) : (
          <div className="overflow-hidden rounded-xl border">
            {selectedItems.map((item) => {
              const status = item.kind === "request" ? "requested" : item.kind === "reservation" ? "reserved" : item.returned ? "returned" : item.overdue ? "overdue" : "lentOut"
              return (
                <div key={itemKey(item)} className="flex flex-wrap items-center justify-between gap-4 border-b p-4 last:border-b-0">
                  <div className="min-w-0">
                    <p className="font-medium break-words">{itemName(item)}</p>
                    <p className="text-sm text-muted-foreground">
                      <span className={cn("mr-2 inline-block rounded border px-1.5 text-xs", itemClass(item))}>{t(`loans.calendar.status.${status}`)}</span>
                      {item.ends_on ? formatDays(i18n.language, item.starts_on, item.ends_on) : t("loans.calendar.openEnd", { date: formatDays(i18n.language, item.starts_on, item.starts_on) })}
                      {item.is_own ? ` · ${t("loans.calendar.byYou")}` : item.user_name && <> · <Avatar name={item.user_name} image={item.user_image} className="size-5 align-middle" /> {item.user_name}</>}
                    </p>
                    {item.notes && <p className="text-sm break-words text-muted-foreground">{t("loans.notesLabel")}: {item.notes}</p>}
                  </div>
                  {item.kind === "loan" && item.can_change && (
                    <div className="flex flex-wrap gap-2">
                      <Button type="button" variant="outline" size="sm" disabled={returning} onClick={() => void handleReturn(item, false)}>
                        <RotateCcwIcon />{t("loans.markReturned")}
                      </Button>
                      <Button type="button" variant="ghost" size="sm" disabled={returning} aria-label={t("loans.returnNote.returnWith", { name: item.entry_name })} onClick={() => void handleReturn(item, true)}>
                        <MessageSquarePlusIcon />{t("loans.returnNote.withNote")}
                      </Button>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </section>

      {dialog}
    </div>
  )
}
