// The calendar day it is. An inventory with a time zone counts whole days in it, for everybody. Without one it is the
// day of the browser, which the server is told (utils/api/base.ts). See backend/inventory/days.py.

function dayIn(timeZone?: string) {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date())
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((found) => found.type === type)?.value
  return `${part("year")}-${part("month")}-${part("day")}`
}

/** Today in a time zone as "2027-05-01", that of the browser without one. */
export function todayIn(timeZone?: string) {
  try {
    return dayIn(timeZone || undefined)
  } catch {
    // A name that this browser doesn't know.
    return dayIn()
  }
}
