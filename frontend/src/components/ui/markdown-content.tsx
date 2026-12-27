import { Component, lazy, Suspense, type ReactNode } from "react"

const MarkdownRenderer = lazy(() => import("./markdown-renderer"))

// Some inputs make the parser very slow or nest too deep for it. Longer texts are shown as written.
const MAXIMUM_LENGTH = 10_000

/** Renders Markdown. The text is shown as written until the renderer has loaded, and if rendering fails. */
export function MarkdownContent({ source }: { source: string }) {
  const written = <div className="text-sm leading-6 break-words whitespace-pre-wrap">{source}</div>
  if (source.length > MAXIMUM_LENGTH) return written

  return (
    <FallbackBoundary key={source} fallback={written}>
      <Suspense fallback={written}>
        <MarkdownRenderer source={source} />
      </Suspense>
    </FallbackBoundary>
  )
}

class FallbackBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}
