import { useTranslation } from "react-i18next"
import { LanguagesIcon } from "lucide-react"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"

/** The languages of the app, each by its own name. */
const LANGUAGES: Record<string, string> = { de: "Deutsch", en: "English", es: "Español", fr: "Français" }

/** Changes the language of the app at once. The browser remembers it. */
export function LanguageSelect({ className, compact = false }: { className?: string; compact?: boolean }) {
  const { t, i18n } = useTranslation()
  const language = i18n.resolvedLanguage ?? "en"
  return (
    <Select value={language} itemToStringLabel={(value) => LANGUAGES[value] ?? value} onValueChange={(value) => { if (value) void i18n.changeLanguage(value) }}>
      <SelectTrigger className={className} size={compact ? "sm" : "default"} aria-label={t("settings.languageLabel")}>
        {compact && <LanguagesIcon className="text-muted-foreground" aria-hidden="true" />}
        <SelectValue />
      </SelectTrigger>
      <SelectContent align={compact ? "end" : "center"} alignItemWithTrigger={!compact}>
        {Object.entries(LANGUAGES).map(([value, name]) => <SelectItem key={value} value={value} lang={value}>{name}</SelectItem>)}
      </SelectContent>
    </Select>
  )
}

/** The first line of every page that visitors see without an account: they have no settings. */
export function VisitorLanguage() {
  return (
    <div className="-mb-2 flex justify-end">
      <LanguageSelect compact />
    </div>
  )
}
