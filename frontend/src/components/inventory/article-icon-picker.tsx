import { useState } from "react"
import { useTranslation } from "react-i18next"
import { Shapes } from "lucide-react"
import { articleIconOptions, getArticleIcon } from "@/utils/article-icons"
import { cn } from "@/lib/utils"


type Props = { value: string | null | undefined; onChange: (value: string) => void; hideIconPreview?: boolean; /** Shown while no icon is chosen, instead of the default "Package". */ emptyLabel?: string }

export function ArticleIconPicker({ value, onChange, hideIconPreview: hideIconPreview = false, emptyLabel }: Props) {
  const { t } = useTranslation()
  const [query, setQuery] = useState("")
  const [expanded, setExpanded] = useState(false)
  const selectedIcon = !value && emptyLabel ? Shapes : getArticleIcon(value)
  const filteredIcons = articleIconOptions.filter(([name]) => name.toLowerCase().includes(query.toLowerCase()))

  return (
    <div className="grid gap-2">
      {hideIconPreview ? (
        <button
          type="button"
          onClick={() => setExpanded((current) => !current)}
          aria-expanded={expanded}
          aria-label={t("articleIconPicker.choose")}
          title={t("articleIconPicker.choose")}
          className="inline-flex size-9 items-center justify-center rounded-lg border bg-background text-muted-foreground transition hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <Shapes className="size-4" />
        </button>
      ) : (
        <button
          type="button"
          onClick={() => setExpanded((current) => !current)}
          aria-expanded={expanded}
          className="flex items-center gap-3 rounded-lg border bg-muted/30 p-2 text-left transition hover:border-foreground/20"
        >
          <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
            {(() => { const Icon = selectedIcon; return <Icon className="size-5" /> })()}
          </span>
          <span className="min-w-0 flex-1 text-sm">{value || emptyLabel || "Package"}</span>
          <span className="text-xs text-muted-foreground">{expanded ? t("articleIconPicker.hide") : t("articleIconPicker.choose")}</span>
        </button>
      )}
      {expanded && <>
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          // Enter would submit the form around the picker.
          onKeyDown={(event) => { if (event.key === "Enter") event.preventDefault() }}
          placeholder={t("articleIconPicker.search")}
          aria-label={t("articleIconPicker.search")}
          className="h-9 min-w-0 rounded-lg border bg-background px-3 text-sm outline-none"
        />
        <div className="grid max-h-52 grid-cols-6 gap-1 overflow-y-auto rounded-lg border bg-background p-2 sm:grid-cols-8">
          {filteredIcons.map(([name, Icon]) => (
            <button
              key={name}
              type="button"
              title={name}
              aria-label={name}
              aria-pressed={name === value}
              onClick={() => onChange(name)}
              // cn() so that the chosen icon keeps its colors under the pointer.
              className={cn("grid aspect-square place-items-center rounded-lg transition hover:bg-primary/10 hover:text-primary", name === value && "bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground")}
            >
              <Icon className="size-5" />
            </button>
          ))}
        </div>
      </>}
    </div>
  )
}