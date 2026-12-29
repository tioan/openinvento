import { useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { CheckIcon, CopyIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

type CopyLinkProps = {
  link: string
  label: string
  /** For something that is no link, like a key: what the button and its answers say. */
  texts?: { copy: string; copied: string; failed: string }
}

/** A link, or another text like a key, to select or copy. */
export default function CopyLink({ link, label, texts }: CopyLinkProps) {
  const { t } = useTranslation()
  const field = useRef<HTMLInputElement>(null)
  // How copying this link went; another link starts without an answer.
  const [result, setResult] = useState<{ link: string; copied: boolean } | null>(null)
  const copied = result?.link === link && result.copied
  const failed = result?.link === link && !result.copied
  const copyText = texts?.copy ?? t("publicLink.copy")

  async function copy() {
    try {
      // Not available without https.
      await navigator.clipboard.writeText(link)
      setResult({ link, copied: true })
    } catch {
      // Selected, the browser's own copy works.
      field.current?.select()
      setResult({ link, copied: false })
    }
  }

  return (
    <>
      <div className="flex gap-2">
        <Input ref={field} readOnly value={link} aria-label={label} onFocus={(event) => event.target.select()} />
        <Button type="button" variant="outline" size="icon" title={copyText} aria-label={copyText} onClick={() => void copy()}>
          {copied ? <CheckIcon /> : <CopyIcon />}
        </Button>
      </div>
      <p role="status" className="sr-only">{copied ? texts?.copied ?? t("publicLink.copied") : ""}</p>
      {failed && <p role="alert" className="text-sm text-destructive">{texts?.failed ?? t("publicLink.copyFailed")}</p>}
    </>
  )
}
