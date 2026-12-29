// Reservations are made for whole days, sent as "2027-05-01". They are the same days in every time zone,
// so they are never converted: only "today" depends on a time zone, see utils/days.ts.
import { inventoryToday } from "@/utils/api/inventory"

/** Today where the inventory counts its days, by default the selected one. */
export function today(inventory?: string) {
  return inventoryToday(inventory)
}

/** The first and last day in the language of the user, as one date if it is the same day. */
export function formatDays(language: string, start: string, end: string) {
  const format = new Intl.DateTimeFormat(language, { dateStyle: "medium", timeZone: "UTC" })
  return start === end ? format.format(new Date(start)) : format.formatRange(new Date(start), new Date(end))
}

/** The due date of a loan, the chosen day written as midnight UTC. In local time it can be the day before. */
export function formatDueDate(language: string, dueAt: string) {
  return formatDays(language, dueAt.slice(0, 10), dueAt.slice(0, 10))
}

/** Whether a text is a day as it is sent, "2027-05-01", and one that exists. */
export function isDay(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const date = new Date(value)
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value
}

/** The day some days later (or earlier). */
export function addDays(day: string, days: number) {
  const date = new Date(day)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

/** The first day of a week in this language, as in Date.getUTCDay(): 0 is Sunday. Monday if the browser can't tell. */
export function firstWeekday(language: string) {
  const locale = new Intl.Locale(language) as Intl.Locale & { getWeekInfo?: () => { firstDay: number } }
  return (locale.getWeekInfo?.().firstDay ?? 1) % 7
}

export function startOfWeek(day: string, weekStart: number) {
  return addDays(day, -((new Date(day).getUTCDay() - weekStart + 7) % 7))
}

/** The first day of the month some months later (or earlier). */
export function addMonths(day: string, months: number) {
  const date = new Date(day)
  return new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + months, 1)).toISOString().slice(0, 10)
}

/** The whole weeks that show a month, or the one week of a day. */
export function visibleDays(day: string, view: "month" | "week", weekStart: number) {
  const first = startOfWeek(view === "month" ? addMonths(day, 0) : day, weekStart)
  const last = view === "month" ? addDays(startOfWeek(addDays(addMonths(day, 1), -1), weekStart), 6) : addDays(first, 6)
  const days = [first]
  while (days[days.length - 1] < last) days.push(addDays(days[days.length - 1], 1))
  return days
}
