import { useEffect, useRef } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

/** Shows the next step of a long list as soon as its end comes near, or with a click. Needs a new key for every step. */
export default function ShowMore({ onMore }: { onMore: () => void }) {
  const { t } = useTranslation()
  const button = useRef<HTMLButtonElement>(null)
  const latest = useRef(onMore)
  useEffect(() => { latest.current = onMore })

  useEffect(() => {
    if (!button.current) return
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) latest.current()
    }, { rootMargin: "400px" })
    observer.observe(button.current)
    return () => observer.disconnect()
  }, [])

  return <Button ref={button} type="button" variant="outline" className="justify-self-center" onClick={onMore}>{t("filteredList.showMore")}</Button>
}
