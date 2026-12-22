import { useId, useState } from "react"
import { useTranslation } from "react-i18next"

import { Switch } from "@/components/ui/switch"

import { forgetRequest, rememberRequest, useRememberedRequests } from "./remembered-requests"

/** Lets visitors keep the private link of a request in this browser. Off until they choose it. */
export default function RememberRequest({ token }: { token: string }) {
  const { t } = useTranslation()
  const id = useId()
  const remembered = useRememberedRequests().includes(token)
  const [failed, setFailed] = useState(false)

  return (
    <div className="grid gap-2 text-sm">
      <div className="flex items-start justify-between gap-4">
        <label htmlFor={id}>
          <span className="block font-medium">{t("collections.requests.remember")}</span>
          <span className="block text-muted-foreground">{t("collections.requests.rememberHint")}</span>
        </label>
        <Switch id={id} checked={remembered} onCheckedChange={(checked) => setFailed(!(checked ? rememberRequest(token) : forgetRequest(token)))} />
      </div>
      {failed && <p className="text-destructive" role="alert">{t("collections.requests.rememberFailed")}</p>}
    </div>
  )
}
