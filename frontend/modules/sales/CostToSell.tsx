import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { salesApi, salesErrorMessage, type SaleCost, type SaleTarget } from "./api"
import { costDetails, costLabel } from "./costs"

// Not a request for every digit of a number.
const DELAY = 250

type Props = {
  target: SaleTarget
  quantity: number
  // The chosen recorded pieces.
  pieces: string[]
}

/** What the pieces that are about to be sold had cost. Nothing for members who may not see purchases. */
export default function CostToSell({ target, quantity, pieces }: Props) {
  const { t, i18n } = useTranslation()
  const question = JSON.stringify({ quantity, pieces })
  // With the question it answers.
  const [answer, setAnswer] = useState<{ question: string; cost: SaleCost | null; error?: unknown } | null>(null)
  const hidden = answer?.cost?.can_see === false

  useEffect(() => {
    if (hidden) return
    let active = true
    const timer = window.setTimeout(() => {
      salesApi.cost(target, JSON.parse(question)).then((cost) => {
        if (active) setAnswer({ question, cost })
      }).catch((error: unknown) => {
        if (active) setAnswer({ question, cost: null, error })
      })
    }, DELAY)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [target, question, hidden])

  if (!answer || hidden) return null
  const { cost } = answer
  if (!cost?.can_see) return <p role="alert" className="text-destructive">{salesErrorMessage(answer.error, t, "sales.errors.cost")}</p>
  // The old answer stays until the new one is there, so nothing jumps.
  const isOld = answer.question !== question
  return (
    <section aria-label={t("sales.cost.title")} aria-busy={isOld} className={`grid gap-1.5 rounded-lg border bg-muted/40 p-3 ${isOld ? "opacity-50" : ""}`}>
      <p className="font-medium">{costLabel(cost, t, i18n.language)}</p>
      {cost.items.map((item) => {
        const details = costDetails(item, t, i18n.language)
        if (cost.items.length === 1) return details.map((detail) => <p key={detail} className="text-muted-foreground">{detail}</p>)
        return (
          <p key={item.entry} className="wrap-anywhere text-muted-foreground">
            <span className="text-foreground">{item.quantity} × {item.entry_name}</span> · {costLabel(item, t, i18n.language)}
            {details.map((detail) => <span key={detail} className="block">{detail}</span>)}
          </p>
        )
      })}
    </section>
  )
}
