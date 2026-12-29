import { useState, type FormEvent, type MouseEvent } from "react"
import { DownloadIcon, FlagIcon, PencilIcon, Trash2Icon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate, useParams } from "react-router"

import { Avatar } from "@/components/avatar"
import { Button } from "@/components/ui/button"
import { useCan } from "@/hooks/use-can"
import { Input } from "@/components/ui/input"
import BaseScreen from "@/layouts/BaseScreen"
import { ApiError } from "@/utils/api/base"

import { errorCode, stocktakeApi, stocktakeErrorMessage, type Line } from "./api"
import FinishDialog from "./FinishDialog"
import LineList from "./LineList"
import { isOpen } from "./lines"
import Progress from "./Progress"
import ScanPanel, { type Here, type ScanInput } from "./ScanPanel"
import { useStocktake } from "./use-stocktake"

export default function StocktakePage() {
  const { stocktakeId = "" } = useParams()
  // A new page per stocktake, so that nothing of one shows under another.
  return <StocktakeView key={stocktakeId} uuid={stocktakeId} />
}

/** The scanner types into what has the focus, and its Enter would click a button again. */
function focusField(event: MouseEvent<HTMLElement>) {
  // Not when a key was used for the click, and not away from another field or a dialog.
  if (event.detail === 0 || (event.target as Element).closest("input, a, [role=dialog]")) return
  event.currentTarget.querySelector<HTMLInputElement>("[data-scan-field] form input")?.focus({ preventScroll: true })
}

function StocktakeView({ uuid }: { uuid: string }) {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const { data, error, load, apply, setStocktake } = useStocktake(uuid)
  const canEdit = useCan("edit", data?.stocktake.inventory)
  const isAdmin = useCan("admin", data?.stocktake.inventory)
  const [input, setInput] = useState<ScanInput | null>(null)
  const [here, setHere] = useState<Here | null>(null)
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set())
  const [failure, setFailure] = useState("")
  const [name, setName] = useState<string | null>(null)
  const [finishing, setFinishing] = useState(false)

  if (error instanceof ApiError && error.status === 404) {
    return (
      <BaseScreen title={t("stocktake.notFound")}>
        <Link to="/app/stocktake" className="text-sm text-primary underline-offset-4 hover:underline">{t("stocktake.back")}</Link>
      </BaseScreen>
    )
  }
  if (!data) {
    if (error === null) return <p className="text-sm text-muted-foreground">{t("stocktake.loading")}</p>
    return (
      <div className="flex flex-col items-start gap-3">
        <p className="text-sm text-destructive" role="alert">{stocktakeErrorMessage(t, error)}</p>
        <Button type="button" variant="outline" onClick={() => void load(true)}>{t("stocktake.retry")}</Button>
      </div>
    )
  }

  const { stocktake, lines, recordsLosses } = data
  const lost = lines.filter((line) => line.state === "lost").length
  const running = stocktake.finished_at === null
  const when = (value: string) => new Date(value).toLocaleString(i18n.language, { dateStyle: "medium", timeStyle: "short" })

  /** Runs a change of these entries. An error is shown above the list. */
  async function run(entries: string[], action: () => Promise<void>) {
    setFailure("")
    setBusy((current) => new Set([...current, ...entries]))
    try {
      await action()
    } catch (reason) {
      setFailure(stocktakeErrorMessage(t, reason))
      if (errorCode(reason) === "stocktake_finished") void load(true)
    } finally {
      setBusy((current) => new Set([...current].filter((entry) => !entries.includes(entry))))
    }
  }

  const tick = (entries: string[], how: "hand" | "place") => run(entries, async () => {
    const results = await stocktakeApi.found(uuid, { entries, seen_in: null, how })
    apply(results.map(({ line }) => line))
  })

  const takeBack = (line: Line) => run([line.entry], async () => {
    const changed = await stocktakeApi.notFound(uuid, line.entry)
    apply(changed ? [changed] : [], changed ? undefined : line.entry)
  })

  function change(changed: Line[], moved: boolean) {
    apply(changed)
    if (!moved) return
    window.dispatchEvent(new Event("openinvento:inventory-moved"))
    // The place of everything in a box has changed with it.
    void load()
  }

  function allThere(box: string, open: Line[]) {
    if (window.confirm(t("stocktake.allThere.question", { name: box, count: open.length }))) void tick(open.map((line) => line.entry), "place")
  }

  async function rename(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    await run([], async () => {
      setStocktake(await stocktakeApi.rename(uuid, (name ?? "").trim()))
      setName(null)
    })
  }

  async function remove() {
    if (!window.confirm(t("stocktake.deleteConfirm", { name: stocktake.name }))) return
    await run([], async () => {
      await stocktakeApi.remove(uuid)
      navigate("/app/stocktake")
    })
  }

  async function finish() {
    await stocktakeApi.finish(uuid)
    setFinishing(false)
    setInput(null)
    await load(true)
  }

  return (
    <BaseScreen
      title={stocktake.name}
      eyebrow={t("modules.stocktake.name")}
      description={[
        stocktake.scope === "inventory" ? t("stocktake.wholeInventory") : stocktake.place_name,
        t("stocktake.startedAt", { time: when(stocktake.started_at) }),
      ].join(" · ")}
      actions={name === null ? (
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" onClick={() => void run([], () => stocktakeApi.download(uuid))}><DownloadIcon />{t("stocktake.download")}</Button>
          {canEdit && <Button type="button" variant="outline" onClick={() => setName(stocktake.name)}><PencilIcon />{t("stocktake.rename")}</Button>}
          {isAdmin && <Button type="button" variant="destructive" onClick={() => void remove()}><Trash2Icon />{t("stocktake.delete")}</Button>}
        </div>
      ) : undefined}
    >
      <div className="grid w-full gap-6" onClick={input === "external" ? focusField : undefined}>
        {name !== null && (
          <form className="flex flex-wrap gap-2" onSubmit={rename}>
            <Input name="stocktake-name" className="min-w-40 flex-1" aria-label={t("stocktake.name")} value={name} maxLength={100} autoFocus required onChange={(event) => setName(event.target.value)} />
            <Button type="submit" disabled={!name.trim()}>{t("stocktake.save")}</Button>
            <Button type="button" variant="outline" onClick={() => setName(null)}>{t("stocktake.cancel")}</Button>
          </form>
        )}

        <div className="grid gap-3">
          <Progress found={lines.filter((line) => line.expected && line.found_at !== null).length} expected={lines.filter((line) => line.expected).length} />
          {!running && (
            <p className="text-sm" role="status">
              {stocktake.finished_by && <><Avatar name={stocktake.finished_by.name} image={stocktake.finished_by.image} className="size-5 align-middle" /> </>}
              {t(stocktake.finished_by ? "stocktake.finishedBy" : "stocktake.finishedAt", { name: stocktake.finished_by?.name, time: when(stocktake.finished_at ?? "") })}
              {" "}{t("stocktake.missingCount", { count: lines.filter(isOpen).length })}
              {lost > 0 && ` ${t("stocktake.lostCount", { count: lost })}`}
            </p>
          )}
        </div>
        {error !== null && <p role="alert" className="text-sm text-destructive">{t("stocktake.errors.reload")}</p>}

        {running && canEdit && (
          <div data-scan-field>
            <ScanPanel
              stocktake={stocktake} lines={lines} input={input} onInput={setInput} here={here} onHere={setHere}
              onFound={(results) => apply(results.map(({ line }) => line))} onTakeBack={takeBack} onChange={(line, moved) => change([line], moved)} onOutdated={() => void load(true)}
            />
          </div>
        )}

        {failure && <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">{failure}</p>}
        <LineList
          stocktake={uuid} lines={lines} running={running} canEdit={canEdit} here={here?.uuid ?? null} busy={busy}
          onTick={(line) => void tick([line.entry], "hand")} onTakeBack={(line) => void takeBack(line)} onAllThere={allThere}
          onChange={(line, moved) => change([line], moved)} onOutdated={() => void load(true)}
        />

        {running && stocktake.can_finish && (
          <div>
            <Button type="button" onClick={() => { void load(true); setFinishing(true) }}><FlagIcon />{t("stocktake.finish.open")}</Button>
          </div>
        )}
      </div>
      {finishing && running && stocktake.can_finish && (
        <FinishDialog
          stocktake={stocktake} lines={lines} recordsLosses={recordsLosses} onChange={change} onOutdated={() => void load(true)}
          onFinish={finish} onClose={() => setFinishing(false)}
        />
      )}
    </BaseScreen>
  )
}
