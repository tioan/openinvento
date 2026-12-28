import { useTranslation } from "react-i18next"
import { useParams } from "react-router"

import ItemPlace from "@/components/ItemPlace"
import { requestState } from "@/components/visitor-requests/decisions"
import RequestStatusView from "@/components/visitor-requests/RequestStatusView"

import { collectionErrorMessage, collectionsApi } from "./api"
import { loanRequestStore } from "./loan-request-store"
import { allDays, itemDays, itemName } from "./request-items"

/** The private link of a visitor who asked to borrow an entry, at /public/collections/requests/<token>. */
export default function PublicRequestPage() {
  const { token = "" } = useParams()
  const { t, i18n } = useTranslation()
  return (
    <RequestStatusView
      key={token} token={token} store={loanRequestStore}
      load={collectionsApi.requestStatus} withdraw={collectionsApi.withdrawRequest}
      withdrawError={(error) => collectionErrorMessage(error, t, "collections.errors.withdraw")}
      describe={(request) => {
        const state = requestState(request)
        const [first] = request.items
        return {
          title: request.items.length === 1 ? itemName(first) : t("visitorRequests.itemCount", { count: request.items.length }),
          place: request.items.length === 1 && <ItemPlace identifier={first.identifier} path={first.room} />,
          subtitle: allDays(i18n.language, request.items),
          state: t(`collections.requests.state.${state}`),
          stateHint: t(state === "open" ? "visitorRequests.page.open" : `collections.requests.page.${state}`),
          items: request.items.map((item) => ({
            name: itemName(item), place: <ItemPlace identifier={item.identifier} path={item.room} />,
            details: itemDays(i18n.language, item), state: t(`collections.requests.state.${item.state}`),
          })),
          retention: t("collections.requests.privacyRetention", { count: request.retention_days }),
        }
      }}
    />
  )
}
