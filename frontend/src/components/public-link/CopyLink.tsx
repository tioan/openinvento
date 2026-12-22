import { useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, CopyIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

/** A link to select or copy. */
export default function CopyLink({ link, label }: { link: string; label: string }) {
  const { t } = useTranslation()
  const [copiedLink, setCopiedLink] = useState<string | null>(null)
  const copied = copiedLink === link

  async function copy() {
    try {
      // Not available without https; the link can still be selected by hand.
      await navigator.clipboard.writeText(link)
      setCopiedLink(link)
    } catch {
      setCopiedLink(null)
    }
  }

  return (
    <>
      <div className="flex gap-2">
        <Input readOnly value={link} aria-label={label} onFocus={(event) => event.target.select()} />
        <Button type="button" variant="outline" size="icon" title={t("publicLink.copy")} aria-label={t("publicLink.copy")} onClick={() => void copy()}>
          {copied ? <CheckIcon /> : <CopyIcon />}
        </Button>
      </div>
      <p role="status" className="sr-only">{copied ? t("publicLink.copied") : ""}</p>
    </>
  )
}
