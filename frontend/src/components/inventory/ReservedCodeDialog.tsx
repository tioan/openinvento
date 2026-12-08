import { useEffect, useMemo, useState, type FormEvent } from "react"
import { X } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Button } from "@/components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { inventoryApi, type CodeLookupMatch, type InventoryEntry } from "@/utils/api/inventory"
import { formatLabelCode } from "@/utils/label-code"

type ReservedCodeDialogProps = {
	reserved: { code: string; inventory: { uuid: string; name: string } }
	onClose: () => void
	onAssigned: (match: CodeLookupMatch) => Promise<void> | void
}

type Mode = "choose" | "create" | "pick"
type RootType = "area" | "article"

/** Offered when a scanned code came from a preprinted sheet and no entry holds it yet. */
export default function ReservedCodeDialog({ reserved, onClose, onAssigned }: ReservedCodeDialogProps) {
	const { t } = useTranslation()
	const [mode, setMode] = useState<Mode>("choose")
	const [name, setName] = useState("")
	const [type, setType] = useState<RootType>("article")
	const [entries, setEntries] = useState<InventoryEntry[] | null>(null)
	const [search, setSearch] = useState("")
	const [error, setError] = useState("")
	const [isBusy, setIsBusy] = useState(false)

	useEffect(() => {
		if (mode !== "pick") return
		let active = true
		inventoryApi.listEntries({ inventory: reserved.inventory.uuid })
			.then((loaded) => { if (active) setEntries(loaded) })
			.catch((reason) => {
				if (!active) return
				setEntries([])
				setError(reason instanceof Error ? reason.message : t("reservedLabels.dialog.errors.load"))
			})
		return () => { active = false }
	}, [mode, reserved.inventory.uuid, t])

	const candidates = useMemo(() => {
		const query = search.trim().toLowerCase()
		return (entries ?? []).filter((entry) => !entry.label_code && (!query || entry.name.toLowerCase().includes(query)))
	}, [entries, search])

	async function assign(entry: string) {
		const match = await inventoryApi.assignReservedCode(reserved.code, entry)
		await onAssigned(match)
	}

	async function assignExisting(entry: InventoryEntry) {
		setError("")
		setIsBusy(true)
		try {
			await assign(entry.uuid)
		} catch (reason) {
			setError(reason instanceof Error ? reason.message : t("reservedLabels.dialog.errors.assign"))
			setIsBusy(false)
		}
	}

	async function createAndAssign(event: FormEvent) {
		event.preventDefault()
		const trimmed = name.trim()
		if (!trimmed) return
		setError("")
		setIsBusy(true)
		const kind = type === "area" ? "areas" : "articles"
		let created: InventoryEntry | null = null
		let labeled = false
		try {
			created = await inventoryApi.create<InventoryEntry>(kind, { name: trimmed, inventory: reserved.inventory.uuid })
			const match = await inventoryApi.assignReservedCode(reserved.code, created.uuid)
			labeled = true
			await onAssigned(match)
		} catch (reason) {
			const message = reason instanceof Error ? reason.message : t("reservedLabels.dialog.errors.assign")
			// Once the entry holds the label, removing it would lose the code, so only a failed assignment cleans up.
			if (created && !labeled) {
				// No orphan entry should stay behind. If it cannot be removed, the member is told and can pick it.
				const orphan = created
				try {
					await inventoryApi.remove(kind, orphan.uuid)
					setError(message)
				} catch {
					setError(`${message} (${orphan.name})`)
					setSearch("")
					setMode("pick")
				}
			} else {
				setError(message)
			}
			setIsBusy(false)
		}
	}

	function back() {
		setError("")
		// Loaded again on the next visit, so entries created or labeled meanwhile show correctly.
		setEntries(null)
		setMode("choose")
	}

	return (
		<Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
			<DialogContent showCloseButton={false} className="flex h-full max-h-[100dvh] w-full flex-col rounded-none p-4 sm:h-auto sm:max-h-[80vh] sm:max-w-md sm:rounded-xl sm:p-6">
				<DialogHeader className="flex-row items-start justify-between gap-4">
					<div>
						<DialogTitle>{t("reservedLabels.dialog.title")}</DialogTitle>
						<DialogDescription className="mt-2">
							{t("reservedLabels.dialog.description", { code: formatLabelCode(reserved.code), inventory: reserved.inventory.name })}
						</DialogDescription>
					</div>
					<DialogClose render={<Button aria-label={t("reservedLabels.dialog.close")} size="icon" variant="ghost" />}>
						<X />
					</DialogClose>
				</DialogHeader>
				{mode === "choose" && (
					<div className="mt-4 grid gap-2">
						<Button onClick={() => setMode("create")}>{t("reservedLabels.dialog.createNew")}</Button>
						<Button variant="outline" onClick={() => setMode("pick")}>{t("reservedLabels.dialog.pickExisting")}</Button>
					</div>
				)}
				{mode === "create" && (
					<form className="mt-4 grid gap-4" onSubmit={(event) => void createAndAssign(event)}>
						<label className="grid gap-1.5 text-sm font-medium">
							{t("reservedLabels.dialog.name")}
							<Input required value={name} onChange={(event) => setName(event.target.value)} />
						</label>
						<label className="grid gap-1.5 text-sm font-medium">
							{t("reservedLabels.dialog.type")}
							<select className="h-9 w-full min-w-0 rounded-lg border bg-background px-2" value={type} onChange={(event) => setType(event.target.value as RootType)}>
								<option value="article">{t("reservedLabels.dialog.types.article")}</option>
								<option value="area">{t("reservedLabels.dialog.types.area")}</option>
							</select>
						</label>
						<div className="flex gap-2">
							<Button type="button" variant="ghost" onClick={back} disabled={isBusy}>{t("reservedLabels.dialog.back")}</Button>
							<Button type="submit" className="flex-1" disabled={isBusy || !name.trim()}>{t("reservedLabels.dialog.create")}</Button>
						</div>
					</form>
				)}
				{mode === "pick" && (
					<div className="mt-4 flex min-h-0 flex-col gap-3">
						<Input aria-label={t("reservedLabels.dialog.search")} placeholder={t("reservedLabels.dialog.search")} value={search} onChange={(event) => setSearch(event.target.value)} />
						{entries !== null && candidates.length === 0 ? (
							<p className="text-sm text-muted-foreground">{t("reservedLabels.dialog.noEntries")}</p>
						) : (
							<ul className="min-h-0 divide-y overflow-y-auto rounded-lg border">
								{candidates.map((entry) => (
									<li key={entry.uuid}>
										<button
											type="button"
											disabled={isBusy}
											aria-label={t("reservedLabels.dialog.assign", { name: entry.name })}
											className="flex min-h-16 w-full flex-col items-start justify-center gap-0.5 p-3 text-left transition-colors hover:bg-muted/50 disabled:opacity-50 sm:min-h-0"
											onClick={() => void assignExisting(entry)}
										>
											<span className="font-medium">{entry.name}</span>
											<span className="text-xs text-muted-foreground">{t(`manageCodes.types.${entry.type}`, { defaultValue: entry.type })}</span>
										</button>
									</li>
								))}
							</ul>
						)}
						<Button type="button" variant="ghost" onClick={back} disabled={isBusy}>{t("reservedLabels.dialog.back")}</Button>
					</div>
				)}
				{error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
			</DialogContent>
		</Dialog>
	)
}
