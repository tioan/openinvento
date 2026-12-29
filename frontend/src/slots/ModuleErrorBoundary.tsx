import { Component, type ErrorInfo, type ReactNode } from "react"
import { useTranslation } from "react-i18next"

function ModuleFailed({ module }: { module: string }) {
  const { t } = useTranslation()
  return (
    <p role="alert" className="rounded-xl border p-4 text-sm text-destructive">
      {t("moduleFailed", { name: t(`modules.${module}.name`, { defaultValue: module }) })}
    </p>
  )
}

/** Keeps the rest of the page when a component of an external module fails. */
export class ModuleErrorBoundary extends Component<{ module: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`Module "${this.props.module}" failed`, error, info.componentStack)
  }

  render() {
    return this.state.failed ? <ModuleFailed module={this.props.module} /> : this.props.children
  }
}
