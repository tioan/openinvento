// Loaded on demand by markdown-content.tsx, so the Markdown parser is not part of the main file.
import Markdown, { type Components } from "react-markdown"
import { cn } from "cn"
import { markdownOptions } from "@/lib/markdown-rules"

const components: Components = {
  h1: ({ node: _node, ...props }) => <h1 {...props} className="text-base font-semibold" />,
  h2: ({ node: _node, ...props }) => <h2 {...props} className={cn("text-base font-semibold", props.className)} />,
  h3: ({ node: _node, ...props }) => <h3 {...props} className="font-semibold" />,
  h4: ({ node: _node, ...props }) => <h4 {...props} className="font-semibold" />,
  h5: ({ node: _node, ...props }) => <h5 {...props} className="font-semibold" />,
  h6: ({ node: _node, ...props }) => <h6 {...props} className="font-semibold" />,
  a: ({ node: _node, href, ...props }) => {
    const external = /^https?:/i.test(href ?? "")
    return (
      <a
        {...props}
        href={href}
        target={external ? "_blank" : undefined}
        rel={external ? "noopener noreferrer" : undefined}
        className="text-primary underline underline-offset-2 [overflow-wrap:anywhere]"
      />
    )
  },
  ul: ({ node: _node, ...props }) => <ul {...props} className="list-disc pl-5" />,
  ol: ({ node, ...props }) => {
    // Room for long numbers, as in a list that starts with "1995.".
    const items = node?.children.filter((child) => child.type === "element").length ?? 1
    const digits = String((props.start ?? 1) + items - 1).length
    return <ol {...props} className="list-decimal" style={{ paddingInlineStart: `${digits + 1.5}ch` }} />
  },
  blockquote: ({ node: _node, ...props }) => <blockquote {...props} className="grid grid-cols-1 gap-3 border-l-2 pl-3 text-muted-foreground" />,
  code: ({ node: _node, ...props }) => <code {...props} className="rounded bg-muted px-1 py-0.5 font-mono text-[0.9em] [overflow-wrap:anywhere]" />,
  pre: ({ node: _node, ...props }) => <pre {...props} className="overflow-x-auto rounded-md bg-muted p-3 [&_code]:bg-transparent [&_code]:p-0 [&_code]:[overflow-wrap:normal]" />,
  hr: ({ node: _node, ...props }) => <hr {...props} className="border-border" />,
  table: ({ node: _node, ...props }) => (
    <div className="overflow-x-auto">
      <table {...props} className="border-collapse" />
    </div>
  ),
  th: ({ node: _node, ...props }) => <th {...props} className="border border-border px-2 py-1 text-left align-top font-semibold" />,
  td: ({ node: _node, ...props }) => <td {...props} className="border border-border px-2 py-1 align-top" />,
}

export default function MarkdownRenderer({ source }: { source: string }) {
  return (
    <div className="grid grid-cols-1 gap-3 text-sm leading-6 break-words [&_.task-list-item]:list-none [&_.task-list-item_input]:mr-1.5">
      <Markdown {...markdownOptions} components={components}>
        {source}
      </Markdown>
    </div>
  )
}
