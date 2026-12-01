// One conductor stop as an A2UI v1.0 card, drawn by @a2ui/react from the Basic Catalog only.
import * as React from "react"
import { renderMarkdown } from "@a2ui/markdown-it"
import { A2uiSurface, MarkdownContext } from "@a2ui/react"
import { MessageProcessor, type ActionPayload } from "@a2ui/web_core"
import { basicCatalog } from "@a2ui/web_core/catalogs/basic/v1"

import { post, threadPath } from "@/lib/api"

export type CardContent = { state: string; kind: string; messages: unknown[] }

/** A card's button press as the answer conductor gets: a wait point's approve is `yes`, any other option its
 * letter and the reason, which the reason field must hold. */
export function answerFor(context: Record<string, unknown>): { answer: string; reason: string } | { error: string } {
  const reason = String(context.reason ?? "").trim()
  if (context.approve === true) return { answer: "yes", reason: "" }
  if (!reason) return { error: "Write a reason first: any answer but approve is recorded with why." }
  return { answer: `${String(context.letter ?? "A")}. ${reason}`, reason }
}

export function A2uiCard({ thread, content }: { thread: string; content: CardContent }) {
  // Each snapshot is a complete card, so a new one gets a fresh processor rather than a second createSurface.
  const processor = React.useMemo(() => {
    const p: MessageProcessor<any> = new MessageProcessor([basicCatalog], async (action: ActionPayload) => {
      const surface = p.model.getSurface(action.surfaceId)
      const say = (text: string) => {
        surface?.dataModel.set("/error", text)
      }
      if (action.name !== "answer" || content.state !== "waiting") return
      const answer = answerFor(action.context)
      if ("error" in answer) {
        say(answer.error)
        return
      }
      say("")
      try {
        await post(`${threadPath(thread)}/answer`, answer)
      } catch (e) {
        say((e as Error).message)
      }
    })
    try {
      p.processMessages(content.messages as any)
      return { p, error: null }
    } catch (e) {
      // A card the renderer refuses must not take the timeline down: the stop text above it still reads.
      return { p, error: (e as Error).message }
    }
  }, [thread, content])
  if (processor.error) {
    return <p role="alert" className="text-xs text-destructive">This card could not be drawn: {processor.error}</p>
  }
  const surfaces = Array.from(processor.p.model.surfacesMap.values())
  return (
    <div data-kind="card" data-card={content.kind} data-state={content.state} className="a2ui-card text-sm">
      <MarkdownContext.Provider value={renderMarkdown}>
        {surfaces.map((surface) => (
          <A2uiSurface key={surface.id} surface={surface} />
        ))}
      </MarkdownContext.Provider>
    </div>
  )
}
