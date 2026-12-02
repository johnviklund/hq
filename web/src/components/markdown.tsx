// A live chat's assistant reply as Markdown: markdown-it with raw HTML off and unsafe link schemes refused, then
// DOMPurify, both through @a2ui/markdown-it; every link then opens in a new tab with no access to this page.
import * as React from "react"
import { renderMarkdown } from "@a2ui/markdown-it"

/** The sanitized HTML with each link set to open in a new tab, without an opener or a referrer. */
export function newTabLinks(html: string): string {
  const template = document.createElement("template")
  template.innerHTML = html // a template's content is inert: nothing in it loads or runs
  for (const a of Array.from(template.content.querySelectorAll("a"))) {
    a.setAttribute("target", "_blank")
    a.setAttribute("rel", "noopener noreferrer")
  }
  return template.innerHTML
}

export function Markdown({ text }: { text: string }) {
  const [html, setHtml] = React.useState<string | null>(null)
  React.useEffect(() => {
    let current = true
    renderMarkdown(text).then(
      (out) => current && setHtml(newTabLinks(out)),
      () => current && setHtml(null),
    )
    return () => {
      current = false
    }
  }, [text])
  // Until the first render resolves, or if it fails, the reply reads as plain text.
  if (html === null) return <div className="whitespace-pre-wrap break-words">{text}</div>
  return <div data-markdown className="chat-markdown break-words" dangerouslySetInnerHTML={{ __html: html }} />
}
