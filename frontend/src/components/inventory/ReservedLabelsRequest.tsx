import { useId, useState } from "react"
import { Download } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import { inventoryApi, type CodePdfOptions } from "@/utils/api/inventory"

const MIN_COUNT = 1
const MAX_COUNT = 500

type ReservedLabelsRequestProps = {
	options: Omit<CodePdfOptions, "uuids">
}

/** Requests a sheet of label codes that belong to no entry yet, for printing before the entries exist. */
export default function ReservedLabelsRequest({ options }: ReservedLabelsRequestProps) {
	const { t } = useTranslation()
	const { selectedInventoryUuid } = useSelectedInventory()
	const countId = useId()
	const hintId = useId()
	const [count, setCount] = useState("8")
	const [isRunning, setIsRunning] = useState(false)
	const [error, setError] = useState("")

	async function request() {
		const parsed = Number(count)
		// Only avoids a pointless request, the server decides.
		if (!/^\d+$/.test(count.trim()) || parsed < MIN_COUNT || parsed > MAX_COUNT) {
			setError(t("reservedLabels.request.errors.count", { min: MIN_COUNT, max: MAX_COUNT }))
			return
		}
		if (!selectedInventoryUuid) return
		setError("")
		setIsRunning(true)
		try {
			const pdf = await inventoryApi.reserveLabels({ ...options, inventory: selectedInventoryUuid, count: parsed })
			const url = URL.createObjectURL(pdf)
			const link = document.createElement("a")
			link.href = url
			link.download = "openinvento-reserved-labels.pdf"
			link.click()
			window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
		} catch (reason) {
			setError(reason instanceof Error ? reason.message : t("reservedLabels.request.errors.generate"))
		} finally {
			setIsRunning(false)
		}
	}

	return (
		<section className="mt-6 grid gap-3 border-t pt-4" aria-labelledby={`${countId}-title`}>
			<h2 id={`${countId}-title`} className="font-semibold">{t("reservedLabels.request.title")}</h2>
			<p className="text-xs text-muted-foreground">{t("reservedLabels.request.description")}</p>
			<div className="grid gap-1.5">
				<label htmlFor={countId} className="text-sm font-medium">{t("reservedLabels.request.count")}</label>
				<Input
					id={countId}
					type="number"
					inputMode="numeric"
					min={MIN_COUNT}
					max={MAX_COUNT}
					value={count}
					aria-describedby={hintId}
					onChange={(event) => setCount(event.target.value)}
				/>
				<p id={hintId} className="text-xs text-muted-foreground">{t("reservedLabels.request.countHint", { min: MIN_COUNT, max: MAX_COUNT })}</p>
			</div>
			{error && <p role="alert" className="text-sm text-destructive">{error}</p>}
			<Button variant="outline" onClick={() => void request()} disabled={isRunning || !selectedInventoryUuid}>
				<Download /> {isRunning ? t("reservedLabels.request.submitting") : t("reservedLabels.request.submit")}
			</Button>
		</section>
	)
}
