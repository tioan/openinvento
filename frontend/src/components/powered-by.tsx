import { useTranslation } from "react-i18next"

const WEBSITE = "https://openinvento.github.io/landingpage/"

/** The last line of every page that visitors see without an account. */
export default function PoweredBy() {
  const { t } = useTranslation()
  return (
    <footer className="text-center text-xs text-muted-foreground">
      {t("poweredBy")}{" "}
      {/* No referrer: the address of a public page can hold the secret part of its link. */}
      <a href={WEBSITE} target="_blank" rel="noopener noreferrer" className="font-medium underline underline-offset-4 hover:text-primary">OpenInvento</a>
    </footer>
  )
}
