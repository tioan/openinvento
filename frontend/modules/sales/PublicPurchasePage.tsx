import { useTranslation } from "react-i18next"
import { useParams } from "react-router"

import RequestStatusView from "@/components/visitor-requests/RequestStatusView"

import { salesApi, salesErrorMessage } from "./api"
import { itemName, itemPrice, requestState } from "./purchase-items"
import { purchaseRequestStore } from "./purchase-request-store"

/** The private link of a visitor who asked to buy something, at /public/sales/requests/<token>. */
export default function PublicPurchasePage() {
  const { token = "" } = useParams()
  const { t, i18n } = useTranslation()
  return (
    <RequestStatusView
      key={token} token={token} store={purchaseRequestStore}
      load={salesApi.requestStatus} withdraw={salesApi.withdrawRequest}
      withdrawError={(error) => salesErrorMessage(error, t, "sales.errors.withdrawRequest")}
      describe={(request) => {
        const state = requestState(request)
        const isSingle = request.items.length === 1
        return {
          title: isSingle ? itemName(request.items[0]) : t("visitorRequests.itemCount", { count: request.items.length }),
          subtitle: isSingle ? itemPrice(request.items[0], t, i18n.language) : undefined,
          state: t(`sales.requests.state.${state}`),
          stateHint: t(state === "open" ? "visitorRequests.page.open" : `sales.requests.page.${state}`),
          items: request.items.map((item) => ({
            name: itemName(item), details: itemPrice(item, t, i18n.language), state: t(`sales.requests.state.${item.state}`),
          })),
          retention: t("sales.requests.privacyRetention", { count: request.retention_days }),
        }
      }}
    />
  )
}
