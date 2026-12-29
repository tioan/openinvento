// Requests are for whole days, sent as "2027-05-01". They are the same days in every time zone, so they are
// never converted. The server says which day is today.

export function addDays(day: string, count: number) {
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + count)
  return date.toISOString().slice(0, 10)
}

/** The first and last day in the given language, as one date if it is the same day. */
export function formatDays(language: string, start: string, end: string) {
  const format = new Intl.DateTimeFormat(language, { dateStyle: "medium", timeZone: "UTC" })
  return start === end ? format.format(new Date(start)) : format.formatRange(new Date(start), new Date(end))
}
