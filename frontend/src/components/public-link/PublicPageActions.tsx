import { useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, CopyIcon, ExternalLinkIcon } from "lucide-react"

import { Button, buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"

/** The public page, right from the top of the page it belongs to: open it and copy its link. */
export default function PublicPageActions({ link, onCopyFailed }: { link: string; onCopyFailed: () => void }) {
  const { t } = useTranslation()
  const [copiedLink, setCopiedLink] = useState<string | null>(null)
  const copied = copiedLink === link

  async function copy() {
    try {
      // Not available without https.
      await navigator.clipboard.writeText(link)
      setCopiedLink(link)
    } catch {
      onCopyFailed()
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
    </>
  )
}
