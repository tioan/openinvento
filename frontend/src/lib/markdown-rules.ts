// How user-written text is read as Markdown. Much of it was typed before the app knew Markdown, or by people
// who don't know it, so the parts of CommonMark that would change such text are switched off.
import type { Nodes, Parents, PhrasingContent, Root } from "mdast"
import type { Code, Construct, Extension } from "micromark-util-types"
import type { Options } from "react-markdown"
import remarkBreaks from "remark-breaks"
import remarkGfm from "remark-gfm"

const ASTERISK = 42

// Neither whitespace nor punctuation nor a symbol: what CommonMark counts as part of a word.
const isWordCharacter = (code: Code) => code !== null && code > 0 && /[^\s\p{P}\p{S}]/u.test(String.fromCharCode(code))

// CommonMark turns "10*20*30" into "102030" with an italic 20. Asterisks between two letters or digits are
// read as text before the emphasis rule sees them. Underscores already behave like this.
const intrawordAsterisks: Construct = {
  name: "intrawordAsterisks",
  tokenize(effects, ok, nok) {
    const { previous } = this

    return function start(code: Code): ReturnType<typeof ok> {
      if (!isWordCharacter(previous)) return nok(code)
      effects.enter("data")
      return inside(code)
    }

    function inside(code: Code): ReturnType<typeof ok> {
      if (code === ASTERISK) {
        effects.consume(code)
        return inside
      }
      effects.exit("data")
      return isWordCharacter(code) ? ok(code) : nok(code)
    }
  },
}

const plainText: Extension = {
  text: { [ASTERISK]: intrawordAsterisks },
  disable: {
    null: [
      // Indented lines are not code.
      "codeIndented",
      // A line of "---" or "===" doesn't turn the line above it into a heading.
      "setextUnderline",
      // Tags are shown as they were typed, with their line breaks.
      "htmlFlow",
      "htmlText",
      // A line like "[Shelf]: basement" stays visible instead of defining a link reference.
      "definition",
    ],
  },
}

function remarkPlainText(this: { data(): object }) {
  const data = this.data() as { micromarkExtensions?: Extension[] }
  ;(data.micromarkExtensions ??= []).push(plainText)
}

// Web, mail, a path on this site or a place on the page. "//host" and "/\host" would leave the site.
const isAllowedLink = (url: string) => /^(https?:\/\/|mailto:|#|\/(?![/\\]|%5c))/i.test(url)

// Other links stay as they were written. Images become links: loading them would tell their host who reads.
function remarkSafeLinks() {
  return (tree: Root, file: { value: unknown }) => rewriteLinks(tree, String(file.value), false)
}

function rewriteLinks(parent: Parents, source: string, insideLink: boolean) {
  parent.children = (parent.children as Nodes[]).flatMap((node): Nodes[] => {
    if ("children" in node) rewriteLinks(node, source, insideLink || node.type === "link")
    if (node.type !== "link" && node.type !== "image") return [node]

    const written: PhrasingContent = { type: "text", value: source.slice(node.position?.start.offset, node.position?.end.offset) }
    if (!isAllowedLink(node.url)) return [written]
    if (node.type === "link") return [node]

    const label: PhrasingContent = { type: "text", value: node.alt || node.url }
    if (insideLink) return [label]
    return [{ type: "text", value: "!" }, { type: "link", url: node.url, title: node.title, children: [label] }]
  }) as Parents["children"]
}

/** The options of react-markdown, without what only concerns the look. */
export const markdownOptions: Pick<Options, "remarkPlugins" | "urlTransform"> = {
  // Line breaks stay, and a single "~" doesn't strike through ("~5 to ~7").
  remarkPlugins: [[remarkGfm, { singleTilde: false }], remarkPlainText, remarkSafeLinks, remarkBreaks],
  urlTransform: (url) => (isAllowedLink(url) ? url : ""),
}
