import { useTranslation } from "react-i18next"
import { ExternalLinkIcon, RefreshCwIcon } from "lucide-react"

import { Button } from "@/components/ui/button"

import CopyLink from "./CopyLink"

// onReplace is missing for people who can't replace it.
type PublicLinkProps = { link: string; busy: boolean; onReplace?: () => void }

/** The link to a public page: copy, open and replace it. */
export default function PublicLink({ link, busy, onReplace }: PublicLinkProps) {
  const { t } = useTranslation()
  return (
    <div className="grid gap-2">
      <CopyLink link={link} label={t("publicLink.link")} />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <a href={link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-primary underline-offset-4 hover:underline">
          <ExternalLinkIcon className="size-4" />{t("publicLink.open")}
        </a>
        {onReplace && (
          <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => { if (window.confirm(t("publicLink.newLinkConfirm"))) onReplace() }}>
            <RefreshCwIcon />{t("publicLink.newLink")}
          </Button>
        )}
      </div>
    </div>
  )
}
