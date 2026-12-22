// Reservations are made for whole days, sent as "2027-05-01". They are the same days in every time zone,
// so they are never converted: only "today" depends on where the user is.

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
