// Reservations are made for whole days, sent as "2027-05-01". They are the same days in every time zone,
// so they are never converted: only "today" depends on where the user is. The server is told (utils/api/base.ts).

export function toDay(date: Date) {
  const pad = (value: number) => String(value).padStart(2, "0")
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function today() {
  return toDay(new Date())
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
