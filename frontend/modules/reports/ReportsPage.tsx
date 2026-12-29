import { useCallback } from "react"
import { useTranslation } from "react-i18next"

import Choice from "@/components/choice"
import { useAddressChoice } from "@/hooks/use-address-choice"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { fieldValueText } from "@/utils/field-values"
import { getFieldLabel } from "@/utils/i18n-labels"

import { missingKinds, reportsApi, unusedMonths, type MissingKind, type ReportEntry } from "./api"
import { ReportList, type ReportSection } from "./ReportList"
import { useReport } from "./use-report"

const REPORTS = { incomplete: IncompleteReport, unused: UnusedReport, duplicates: DuplicatesReport, expiring: ExpiringReport }
type ReportName = keyof typeof REPORTS
const NAMES = Object.keys(REPORTS) as ReportName[]
// What a report shows is in the address by these names. Another report starts without them.
const KIND = "kind"
const MONTHS = "months"

/** The chosen report and what it shows are in the address: a link leads there, and so does the way back from an entry. */
export default function ReportsPage() {
  const { t } = useTranslation()
  const { selectedInventoryUuid } = useSelectedInventory()
  const [name, open] = useAddressChoice("report", NAMES, "incomplete", [KIND, MONTHS])
  const Report = REPORTS[name]

  return (
    <BaseScreen title={t("modules.reports.name")} description={t("reports.pageDescription")}>
      {selectedInventoryUuid ? (
        <div className="grid gap-6">
          <Choice label={t("reports.tabs")} options={NAMES} value={name} textOf={(each) => t(`reports.${each}.title`)} onChange={open} />
          {/* A new report per inventory, so one inventory's entries never show under another. */}
          <Report key={`${name} ${selectedInventoryUuid}`} inventory={selectedInventoryUuid} />
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">{t("search.noInventory")}</p>
      )}
    </BaseScreen>
  )
}

const oneSection = (rows: ReportSection["rows"]): ReportSection[] => [{ key: "all", rows }]
const rowOf = (entry: ReportEntry, note?: string) => ({ key: entry.uuid, entry, note })

/** What lacks an image, a category, a location or a label code, one kind at a time. */
function IncompleteReport({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const { rows, failed } = useReport(useCallback(() => reportsApi.incomplete(inventory), [inventory]))
  const [kind, setKind] = useAddressChoice(KIND, missingKinds, "image")
  const lacking = (missing: MissingKind) => rows?.filter((entry) => entry.missing.includes(missing)) ?? []

  return (
    <ReportList
      key={kind} title={t("reports.incomplete.title")} description={t("reports.incomplete.description")} failed={failed} empty={t("reports.incomplete.empty")}
      sections={rows && oneSection(lacking(kind).map((entry) => rowOf(entry)))}
    >
      {rows && <Choice
        size="sm" label={t("reports.incomplete.title")} options={missingKinds} value={kind} onChange={setKind}
        textOf={(each) => t(`reports.incomplete.missing.${each}`)} countOf={(each) => lacking(each).length}
      />}
    </ReportList>
  )
}

function UnusedReport({ inventory }: { inventory: string }) {
  const { t, i18n } = useTranslation()
  const [months, setMonths] = useAddressChoice(MONTHS, unusedMonths, 12)
  const { rows, failed } = useReport(useCallback(() => reportsApi.unused(inventory, months), [inventory, months]))
  const day = (moment: string) => new Date(moment).toLocaleDateString(i18n.language)

  return (
    <ReportList
      key={months} title={t("reports.unused.title")} description={t("reports.unused.description")} failed={failed} empty={t("reports.unused.empty")}
      sections={rows && oneSection(rows.map((entry) => rowOf(entry, t("reports.unused.lastUsed", { date: day(entry.last_used) }))))}
    >
      <Choice size="sm" label={t("reports.unused.period")} options={unusedMonths} value={months} onChange={setMonths} textOf={(count) => t("reports.unused.months", { count })} />
    </ReportList>
  )
}

function DuplicatesReport({ inventory }: { inventory: string }) {
  const { t } = useTranslation()
  const { rows, failed } = useReport(useCallback(() => reportsApi.duplicates(inventory), [inventory]))
  return (
    <ReportList
      title={t("reports.duplicates.title")} description={t("reports.duplicates.description")} failed={failed} empty={t("reports.duplicates.empty")}
      sections={rows && rows.map(({ reason, code, entries }) => ({
        key: `${reason} ${code ?? entries[0].uuid}`,
        title: t(`reports.duplicates.${reason}`, { code }),
        rows: entries.map((entry) => rowOf(entry)),
      }))}
    />
  )
}

function ExpiringReport({ inventory }: { inventory: string }) {
  const { t, i18n } = useTranslation()
  const { rows, failed } = useReport(useCallback(() => reportsApi.expiring(inventory), [inventory]))
  return (
    <ReportList
      title={t("reports.expiring.title")} description={t("reports.expiring.description")} failed={failed} empty={t("reports.expiring.empty")}
      sections={rows && oneSection(rows.map((entry) => ({
        key: `${entry.uuid} ${entry.field.key}`, entry, note: `${getFieldLabel(entry.field)}: ${fieldValueText(entry.date, t, i18n.language)}`,
      })))}
    />
  )
}
