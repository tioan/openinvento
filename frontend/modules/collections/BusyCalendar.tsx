import { useState } from "react"
import { useTranslation } from "react-i18next"
import { ChevronLeftIcon, ChevronRightIcon } from "lucide-react"
import { cn } from "cn"

import { Button } from "@/components/ui/button"

import type { BusyPeriod } from "./api"
import { addDays, today } from "./dates"

type BusyCalendarProps = {
  periods: BusyPeriod[]
  // The chosen days, or "".
  startsOn: string
  endsOn: string
}

const MONTHS = 12

/** One month at a time with the days on which nothing is free. It only shows them; the days are chosen in the form. */
export default function BusyCalendar({ periods, startsOn, endsOn }: BusyCalendarProps) {
  const { t, i18n } = useTranslation()
  const [offset, setOffset] = useState(0)
  const now = today()
  const [year, month] = now.split("-").map(Number)
  // Days are plain dates, calculated in UTC so that no time zone or daylight saving time shifts them.
  const first = new Date(Date.UTC(year, month - 1 + offset, 1))
  const length = new Date(Date.UTC(year, month + offset, 0)).getUTCDate()
  const start = first.toISOString().slice(0, 10)
  const days = Array.from({ length }, (_, index) => addDays(start, index))
  // Weeks start on Monday.
  const blanks = (first.getUTCDay() + 6) % 7
  const format = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(i18n.language, { ...options, timeZone: "UTC" })
  const weekday = format({ weekday: "short" })
  const fullDate = format({ dateStyle: "long" })

  return (
    <div className="grid gap-2 rounded-lg border p-3">
      <div className="flex items-center justify-between">
        <Button type="button" variant="ghost" size="icon-sm" disabled={offset === 0} aria-label={t("collections.requests.previousMonth")} onClick={() => setOffset(offset - 1)}><ChevronLeftIcon /></Button>
        <p className="font-medium" aria-live="polite">{format({ month: "long", year: "numeric" }).format(first)}</p>
        <Button type="button" variant="ghost" size="icon-sm" disabled={offset === MONTHS} aria-label={t("collections.requests.nextMonth")} onClick={() => setOffset(offset + 1)}><ChevronRightIcon /></Button>
      </div>
      <div className="grid grid-cols-7 gap-1 text-center text-xs text-muted-foreground" aria-hidden="true">
        {/* 2024-01-01 was a Monday. */}
        {Array.from({ length: 7 }, (_, index) => <span key={index}>{weekday.format(new Date(Date.UTC(2024, 0, 1 + index)))}</span>)}
      </div>
      <ul className="grid grid-cols-7 gap-1 text-center">
        {days.map((day, index) => {
          const taken = periods.some((period) => period.starts_on <= day && day <= period.ends_on)
          const chosen = startsOn !== "" && startsOn <= day && day <= (endsOn || startsOn)
          return (
            <li
              key={day}
              style={index === 0 ? { gridColumnStart: blanks + 1 } : undefined}
              className={cn(
                "rounded-md py-1",
                day < now && "opacity-40",
                taken && "bg-muted text-muted-foreground line-through",
                chosen && "ring-2 ring-primary",
              )}
            >
              <span aria-hidden="true">{index + 1}</span>
              <span className="sr-only">{fullDate.format(new Date(day))}{taken && `, ${t("collections.requests.taken")}`}</span>
            </li>
          )
        })}
      </ul>
      <p className="text-xs text-muted-foreground">{t("collections.requests.calendarHint")}</p>
    </div>
  )
}
