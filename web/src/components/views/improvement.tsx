// A factory's Improvement view: the lessons its runs taught it, from its hq-brain, then the decision log by day.
import { Badge } from "@/components/ui/badge"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Markdown } from "@/components/markdown"
import { ChevronRightIcon } from "lucide-react"
import { dayLabel, startOfDay } from "./activity"
import { Empty } from "./page"

type Lesson = {
  name: string
  title: string
  text: string
  summary?: string | null
  created?: string | null
  status?: string | null
  promoted_to?: string | null
}
type Decision = Record<string, unknown>
export type Improvement = {
  lessons: { brain: string | null; lessons: Lesson[]; missing?: string }
  decisions: { records: Decision[]; total?: number; missing?: string }
}
/** What the factory learned and what people decided: the brain's lessons, then the decision log by day. */
/** A server message with `inline code` in backticks, shown as code rather than literal backticks. */
function withCode(message: string) {
  return message.split(/`([^`]+)`/).map((part, i) =>
    i % 2 ? (
      <code key={i} className="font-mono text-xs">
        {part}
      </code>
    ) : (
      part
    ),
  )
}

/** Newest lesson first, as the decision log reads: by `created`, then by file name, which starts with the date. */
const newestFirst = (lessons: Lesson[]) =>
  [...lessons].sort((a, b) => (b.created ?? "").localeCompare(a.created ?? "") || b.name.localeCompare(a.name))

export function ImprovementView({ data }: { data: Improvement }) {
  return (
    <div className="space-y-10 pb-10">
      <p className="text-sm text-muted-foreground">
        What this factory's runs taught it, and the approvals and answers people gave conductor.
      </p>
      <Lessons data={data.lessons} />
      <Decisions data={data.decisions} />
    </div>
  )
}

function SectionHead({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <div className="space-y-0.5">
      <h2 id={id} className="text-base font-semibold">
        {title}
      </h2>
      <p className="text-sm text-muted-foreground">{children}</p>
    </div>
  )
}

const shortDate = (iso: string | null) => {
  const d = iso ? new Date(`${iso.slice(0, 10)}T00:00:00`) : null
  return d && !Number.isNaN(d.getTime())
    ? d.toLocaleDateString(undefined, {
        day: "numeric",
        month: "short",
        ...(d.getFullYear() !== new Date().getFullYear() && { year: "numeric" }),
      })
    : null
}

function Lessons({ data }: { data: Improvement["lessons"] }) {
  return (
    <section className="space-y-3" aria-labelledby="lessons-heading">
      <SectionHead id="lessons-heading" title="Lessons">
        {data.brain ? (
          <>
            What runs taught the factory, from{" "}
            <span className="font-mono text-xs [overflow-wrap:anywhere]">{data.brain}/wiki/lessons</span>. A lesson in a
            skill now changes how agents work.
          </>
        ) : (
          "What runs taught the factory."
        )}
      </SectionHead>
      {data.lessons.length ? (
        <ul className="divide-y rounded-lg border">
          {newestFirst(data.lessons).map((l) => {
            const date = shortDate(l.created ?? null)
            return (
              <li key={l.name} data-testid="lesson">
                <Collapsible className="group/lesson">
                  <CollapsibleTrigger className="flex w-full items-start gap-2 px-4 py-3 text-left text-sm hover:bg-muted/40 focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none">
                    <ChevronRightIcon
                      aria-hidden
                      className="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/lesson:rotate-90"
                    />
                    <span className="min-w-0 flex-1 space-y-0.5">
                      <span className="block font-medium text-balance">{l.title}</span>
                      {l.summary && <span className="block text-muted-foreground">{l.summary}</span>}
                      <span className="flex flex-wrap items-center gap-x-2 gap-y-1 pt-1 text-xs text-muted-foreground">
                        {date && <time dateTime={l.created ?? undefined}>{date}</time>}
                        {l.promoted_to ? (
                          <Badge variant="secondary" className="font-normal" title={l.promoted_to}>
                            In a skill
                          </Badge>
                        ) : (
                          l.status &&
                          l.status !== "active" && (
                            <Badge variant="outline" className="font-normal">
                              {l.status[0].toUpperCase() + l.status.slice(1)}
                            </Badge>
                          )
                        )}
                      </span>
                    </span>
                  </CollapsibleTrigger>
                  <CollapsibleContent>
                    <div className="space-y-3 border-t bg-muted/20 px-4 py-4 pl-10 text-sm">
                      <Markdown text={l.text} />
                      {l.promoted_to && (
                        <p className="text-xs text-muted-foreground">
                          Promoted to <span className="font-mono [overflow-wrap:anywhere]">{l.promoted_to}</span>
                        </p>
                      )}
                    </div>
                  </CollapsibleContent>
                </Collapsible>
              </li>
            )
          })}
        </ul>
      ) : (
        <Empty>{withCode(data.missing ?? `No lessons in ${data.brain}/wiki/lessons yet.`)}</Empty>
      )}
    </section>
  )
}

const text = (v: unknown) => (typeof v === "string" ? v : v == null ? "" : String(v))

/** "approve" reads Approved; an answer names the option picked, as "Answered A". */
function decisionLabel(r: Decision): string {
  const d = text(r.decision)
  const ctx = (r.context && typeof r.context === "object" ? r.context : {}) as Record<string, unknown>
  if (d === "approve") return "Approved"
  if (d === "answer") return ctx.answer ? `Answered ${text(ctx.answer)}` : "Answered"
  return d ? d[0].toUpperCase() + d.slice(1) : text(r.kind) || "Decision"
}

function targetLink(r: Decision): { label: string; url: string | null } {
  const repo = text(r.repo)
  const target = text(r.target)
  const n = target.match(/^#(\d+)$/)?.[1]
  return {
    label: `${repo.split("/").pop() ?? repo}${target}`,
    url: repo && n ? `https://github.com/${repo}/issues/${n}` : null,
  }
}

function Decisions({ data }: { data: Improvement["decisions"] }) {
  const today = startOfDay(new Date())
  const days: { label: string; rows: { r: Decision; at: Date | null }[] }[] = []
  for (const r of data.records) {
    const at = r.at ? new Date(text(r.at)) : null
    const when = at && !Number.isNaN(at.getTime()) ? at : null
    const label = dayLabel(when, today)
    const last = days[days.length - 1]
    if (last && last.label === label) last.rows.push({ r, at: when })
    else days.push({ label, rows: [{ r, at: when }] })
  }
  const actors = new Set(data.records.map((r) => text(r.actor)))
  return (
    <section className="space-y-3" aria-labelledby="decisions-heading">
      <SectionHead id="decisions-heading" title="Decisions">
        Every approval and answer given to conductor, newest first, from{" "}
        <code className="font-mono text-xs">scores/decisions.jsonl</code>
        {data.total != null && data.total > data.records.length
          ? `: the latest ${data.records.length} of ${data.total}.`
          : "."}
      </SectionHead>
      {data.records.length ? (
        <div className="space-y-6">
          {days.map((day) => (
            <div key={day.label} className="space-y-2">
              <h3 className="text-xs font-medium text-muted-foreground">{day.label}</h3>
              <ul className="divide-y rounded-lg border">
                {day.rows.map(({ r, at }, i) => {
                  const t = targetLink(r)
                  const point = text((r.context as Record<string, unknown> | undefined)?.point)
                  return (
                    <li
                      key={text(r.id) || i}
                      data-testid="decision"
                      className="grid grid-cols-[3.5rem_minmax(0,1fr)] gap-x-3 px-4 py-3 text-sm"
                    >
                      <span className="pt-px text-xs text-muted-foreground tabular-nums">
                        {at && (
                          <time dateTime={at.toISOString()} title={at.toLocaleString()}>
                            {at.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}
                          </time>
                        )}
                      </span>
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                          {t.url ? (
                            <a
                              href={t.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="font-medium underline-offset-4 hover:underline"
                              title={`${text(r.repo)}${text(r.target)} on GitHub`}
                            >
                              {t.label}
                            </a>
                          ) : (
                            <span className="font-medium">{t.label}</span>
                          )}
                          <span>{decisionLabel(r)}</span>
                          {point && <span className="text-xs text-muted-foreground">at the {point}</span>}
                          {actors.size > 1 && <span className="text-xs text-muted-foreground">by {text(r.actor)}</span>}
                        </div>
                        {text(r.reason) && (
                          <p className="text-pretty break-words text-muted-foreground">{text(r.reason)}</p>
                        )}
                      </div>
                    </li>
                  )
                })}
              </ul>
            </div>
          ))}
        </div>
      ) : (
        <Empty>{withCode(data.missing ?? "No decisions logged yet.")}</Empty>
      )}
    </section>
  )
}
