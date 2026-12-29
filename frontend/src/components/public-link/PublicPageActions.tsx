import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, CopyIcon, ExternalLinkIcon } from "lucide-react"

import { Button, buttonVariants } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"

/** The public page, right from the top of the page it belongs to: open it and copy its link. */
export default function PublicPageActions({ link }: { link: string }) {
  const { t } = useTranslation()
  const field = useRef<HTMLInputElement>(null)
  // How copying this link went; another link starts without an answer.
  const [result, setResult] = useState<{ link: string; copied: boolean } | null>(null)
  const copied = result?.link === link && result.copied
  const failed = result?.link === link && !result.copied

  // Selected, the browser's own copy works. Again after every try that failed.
  useEffect(() => {
    if (failed) field.current?.select()
  }, [failed, result])

  async function copy() {
    try {
      // Not available without https.
      await navigator.clipboard.writeText(link)
      setResult({ link, copied: true })
    } catch {
      setResult({ link, copied: false })
    }
  }

  return (
    <>
      {/* A link that looks like a button. Button would announce it as a button.
          cn() drops the transparent border of the base, so the outline is visible. */}
      <a href={link} target="_blank" rel="noreferrer" className={cn(buttonVariants({ variant: "outline" }))}>
        <ExternalLinkIcon />{t("publicLink.open")}
      </a>
      <Button type="button" variant="outline" onClick={() => void copy()}>
        {copied ? <CheckIcon /> : <CopyIcon />}{t("publicLink.copy")}
      </Button>
      <p role="status" className="sr-only">{copied ? t("publicLink.copied") : ""}</p>
      {failed && (
        // The top of a page has no field for the link, so it comes with the answer.
        // As wide as the buttons, without making their row wider: w-0 with min-w-full.
        <div className="grid w-0 min-w-full gap-1.5">
          <Input ref={field} readOnly value={link} aria-label={t("publicLink.link")} onFocus={(event) => event.target.select()} />
          <p role="alert" className="text-sm text-destructive">{t("publicLink.copyFailed")}</p>
        </div>
      )}
    </>
  )
}
