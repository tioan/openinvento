import { useState } from "react"
import { useTranslation } from "react-i18next"
import { UserRoundCheckIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"

type TakeOverButtonProps = {
  hasPublicLink: boolean
  busy: boolean
  onTakeOver: (keepLink: boolean) => Promise<boolean>
}

/** Takes over a collection without an owner. If it had a public link, asks what to do with it. */
export default function TakeOverButton({ hasPublicLink, busy, onTakeOver }: TakeOverButtonProps) {
  const { t } = useTranslation()
  const [asking, setAsking] = useState(false)

  async function takeOver(keepLink: boolean) {
    setAsking(false)
    await onTakeOver(keepLink)
  }

  return (
    <>
      <Button type="button" variant="outline" className="justify-self-start" disabled={busy} onClick={() => (hasPublicLink ? setAsking(true) : void takeOver(false))}>
        <UserRoundCheckIcon />{t("collections.takeOver")}
      </Button>
      <Dialog open={asking} onOpenChange={setAsking}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("collections.public.takeOverTitle")}</DialogTitle>
            <DialogDescription>{t("collections.public.takeOverText")}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => void takeOver(true)}>{t("collections.public.keepLink")}</Button>
            <Button type="button" onClick={() => void takeOver(false)}>{t("collections.public.newLink")}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
