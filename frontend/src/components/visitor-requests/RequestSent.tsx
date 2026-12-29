import { useTranslation } from "react-i18next"

import CopyLink from "@/components/public-link/CopyLink"
import { Button } from "@/components/ui/button"
import { DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

import RememberRequest from "./RememberRequest"
import type { RequestStore } from "./request-store"

/** In a dialog, after a visitor sent a request: the private link to the answer, which is shown only now. */
export default function RequestSent({ link, token, store, onClose }: { link: string; token: string; store: RequestStore; onClose: () => void }) {
  const { t } = useTranslation()
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("visitorRequests.sent")}</DialogTitle>
        <DialogDescription>{t("visitorRequests.sentHint")}</DialogDescription>
      </DialogHeader>
      <CopyLink link={link} label={t("visitorRequests.link")} />
      <a href={link} target="_blank" rel="noreferrer" className="justify-self-start text-sm text-primary underline-offset-4 hover:underline">{t("visitorRequests.openLink")}</a>
      <RememberRequest token={token} store={store} />
      <DialogFooter>
        <Button type="button" onClick={onClose}>{t("visitorRequests.done")}</Button>
      </DialogFooter>
    </>
  )
}
