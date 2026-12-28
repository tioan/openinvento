import { useTranslation } from "react-i18next"
import { CheckIcon, PlusIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

export type Requesting = {
  // Whether the visitor already chose something and picks more.
  collecting: boolean
  chosen: boolean
  // Nothing more can be added.
  full: boolean
  onChange: (chosen: boolean) => void
}

// Without requesting, the entry or kit can't be asked for.
type Props = { name: string; requesting: Requesting | undefined; className?: string }

/** Asks to borrow an entry or kit, or adds it to the request that is put together. */
export default function RequestButton({ name, requesting, className }: Props) {
  const { t } = useTranslation()
  if (!requesting) return null
  const style = cn("h-auto min-h-8 py-1 whitespace-normal", className)
  if (!requesting.collecting) {
    return (
      <Button type="button" variant="outline" size="sm" className={style} aria-label={t("collections.requests.askFor", { name })} onClick={() => requesting.onChange(true)}>
        {t("collections.requests.ask")}
      </Button>
    )
  }
  return (
    <Button
      type="button"
      variant={requesting.chosen ? "default" : "outline"}
      size="sm"
      className={style}
      aria-pressed={requesting.chosen}
      aria-label={t("collections.requests.addNamed", { name })}
      disabled={requesting.full && !requesting.chosen}
      onClick={() => requesting.onChange(!requesting.chosen)}
    >
      {requesting.chosen ? <CheckIcon /> : <PlusIcon />}{t(requesting.chosen ? "collections.requests.added" : "collections.requests.add")}
    </Button>
  )
}
