import { useEffect, useState, type FormEvent } from "react"
import { CameraIcon, PlayIcon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link, useNavigate } from "react-router"

import Scanner from "@/components/qr-bar-code/Scanner"
import { Button, buttonVariants } from "@/components/ui/button"
import { Combobox, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxList } from "@/components/ui/combobox"
import { Input } from "@/components/ui/input"
import { lookupScannedCode } from "@/utils/scan-code"

import { joinPath, overlappingStocktakes, stocktakeApi, stocktakeErrorMessage, type Place, type Stocktake } from "./api"

const labelOf = (place: Place) => joinPath([...place.path, place.name])

/** Starts a stocktake of a place, or of the whole inventory. */
export default function StartForm({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [places, setPlaces] = useState<Place[]>([])
  const [scope, setScope] = useState<"inventory" | "place">("place")
  const [place, setPlace] = useState<Place | null>(null)
  const [name, setName] = useState("")
  const [scanning, setScanning] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [overlaps, setOverlaps] = useState<Pick<Stocktake, "uuid" | "name">[]>([])

  useEffect(() => {
    let active = true
    stocktakeApi.places(inventory).then((loaded) => {
      if (active) setPlaces(loaded.sort((a, b) => labelOf(a).localeCompare(labelOf(b), undefined, { numeric: true })))
    }).catch((reason: unknown) => { if (active) setError(reason) })
    return () => { active = false }
  }, [inventory])

  function choose(next: Place | null) {
    setPlace(next)
    setOverlaps([])
  }

  async function scanPlace(code: string) {
    let matches
    try {
      ({ matches } = await lookupScannedCode(code.trim(), inventory))
    } catch (reason) {
      throw new Error(stocktakeErrorMessage(t, reason), { cause: reason })
    }
    const found = places.find((candidate) => matches.some((match) => match.uuid === candidate.uuid))
    if (!found) throw new Error(t("stocktake.start.noPlace", { name: matches[0].name }))
    choose(found)
    setScanning(false)
  }

  async function start(anyway = false) {
    setBusy(true)
    setError(null)
    try {
      const { uuid } = await stocktakeApi.start({ inventory, place: scope === "place" && place ? place.uuid : null, name: name.trim(), anyway })
      navigate(`/app/stocktake/${uuid}`)
    } catch (reason) {
      const running = overlappingStocktakes(reason)
      if (running) setOverlaps(running)
      else setError(reason)
      setBusy(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void start()
  }

  return (
    <form className="grid gap-4 rounded-xl border bg-card p-5" onSubmit={submit}>
      <div>
        <h2 className="font-semibold">{t("stocktake.start.title")}</h2>
        <p className="text-sm text-muted-foreground">{t("stocktake.start.hint")}</p>
      </div>
      <div className="flex flex-wrap gap-2" role="group" aria-label={t("stocktake.start.scope")}>
        {(["place", "inventory"] as const).map((value) => (
          <Button key={value} type="button" variant={scope === value ? "default" : "outline"} aria-pressed={scope === value} data-scope={value} onClick={() => { setScope(value); setOverlaps([]) }}>
            {t(value === "place" ? "stocktake.start.place" : "stocktake.wholeInventory")}
          </Button>
        ))}
      </div>
      {scope === "place" && (
        <div className="flex flex-wrap gap-2">
          <div className="min-w-48 flex-1">
            <Combobox<Place> items={places} value={place} onValueChange={choose} itemToStringValue={(item) => item.uuid} itemToStringLabel={labelOf} disabled={places.length === 0}>
              <ComboboxInput className="h-9 w-full" aria-label={t("stocktake.start.pickPlace")} placeholder={t("stocktake.start.pickPlace")} showClear />
              <ComboboxContent>
                <ComboboxEmpty>{t("stocktake.start.noPlaces")}</ComboboxEmpty>
                <ComboboxList>
                  {(item: Place) => <ComboboxItem key={item.uuid} value={item}>{labelOf(item)}</ComboboxItem>}
                </ComboboxList>
              </ComboboxContent>
            </Combobox>
          </div>
          <Button type="button" variant="outline" className="h-9" aria-pressed={scanning} onClick={() => setScanning((current) => !current)}><CameraIcon />{t("stocktake.start.scan")}</Button>
        </div>
      )}
      {scope === "place" && scanning && <Scanner onClose={() => setScanning(false)} onCodeDetected={scanPlace} />}
      <label className="grid gap-1.5 text-sm">
        {t("stocktake.start.name")}
        <Input name="stocktake-name" value={name} maxLength={100} onChange={(event) => setName(event.target.value)} />
      </label>
      {error !== null && <p role="alert" className="text-sm text-destructive">{stocktakeErrorMessage(t, error)}</p>}
      {overlaps.length > 0 ? (
        <div role="alert" className="grid gap-3 rounded-lg border p-3 text-sm">
          <p>{t("stocktake.start.overlaps")}</p>
          <div className="flex flex-wrap gap-2 *:h-auto *:min-h-9 *:whitespace-normal">
            {overlaps.map((other) => (
              <Link key={other.uuid} to={`/app/stocktake/${other.uuid}`} className={buttonVariants()}>{t("stocktake.start.join", { name: other.name })}</Link>
            ))}
            <Button type="button" variant="outline" disabled={busy} onClick={() => void start(true)}>{t("stocktake.start.anyway")}</Button>
          </div>
        </div>
      ) : (
        <div>
          <Button type="submit" disabled={busy || (scope === "place" && !place)}><PlayIcon />{t("stocktake.start.button")}</Button>
        </div>
      )}
    </form>
  )
}
