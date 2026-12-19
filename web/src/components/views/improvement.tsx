// A factory's Improvement view: one page with no tabs in action order:
// Proposals, Dreaming, Lessons, and Decisions.
import * as React from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { Markdown } from "@/components/markdown"
import { post } from "@/lib/api"
import { ChevronRightIcon, ExternalLinkIcon, GitPullRequestIcon, CircleDotIcon } from "lucide-react"
import { dayLabel, startOfDay } from "./activity"
import { Empty, ReadAt, RefreshButton, Warnings } from "./page"

export type ProposalItem = {
  id: string
  at: string
  updated_at?: string | null
  key: string
  category: string
  kind: "pr" | "issue"
  repo: string
  number: number | null
  url: string
  title: string
  ledger_state: string
  live_state: string
  draft: boolean | null
  stale?: boolean
  evidence: string[]
}

export type DreamingItem = {
  repo: string
  number: number
  title: string
  url: string
  branch: string
  state: "open" | "merged" | "closed"
  draft: boolean
  created_at?: string | null
  updated_at?: string | null
}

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
  proposals: { items: ProposalItem[]; errors: string[]; missing?: string }
  dreaming: { repo: string | null; items: DreamingItem[]; errors: string[]; missing?: string }
  lessons: { brain: string | null; lessons: Lesson[]; missing?: string }
  decisions: { records: Decision[]; total?: number; missing?: string; private_error?: string }
  read_at?: string | null
}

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

export function ImprovementView({
  data,
  factoryId,
  loading,
  onReload,
}: {
  data: Improvement
  factoryId: string
  loading: boolean
  onReload: (refresh?: boolean) => Promise<void>
}) {
  return (
    <div className="space-y-10 pb-10">
      <div className="flex flex-wrap items-center gap-3">
        <p className="min-w-0 flex-1 text-sm text-muted-foreground">
          Act on improve-agent proposals and dreaming pull requests, then review lessons and decisions.
        </p>
        <div className="flex items-center gap-2">
          <ReadAt at={data.read_at} />
          <RefreshButton loading={loading} onClick={() => void onReload(true)} />
        </div>
      </div>
      <Proposals data={data.proposals} factoryId={factoryId} onReload={onReload} />
      <Dreaming data={data.dreaming} factoryId={factoryId} onReload={onReload} />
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

const shortDate = (iso: string | null | undefined) => {
  const d = iso ? new Date(`${iso.slice(0, 10)}T00:00:00`) : null
  return d && !Number.isNaN(d.getTime())
    ? d.toLocaleDateString(undefined, {
        day: "numeric",
        month: "short",
        ...(d.getFullYear() !== new Date().getFullYear() && { year: "numeric" }),
      })
    : null
}

function stateBadge(state: string, draft: boolean | null) {
  if (state === "open" && draft) {
    return (
      <Badge variant="outline" className="font-normal">
        Draft
      </Badge>
    )
  }
  if (state === "open") {
    return (
      <Badge variant="default" className="font-normal">
        Open
      </Badge>
    )
  }
  if (state === "merged") {
    return (
      <Badge variant="secondary" className="font-normal">
        Merged
      </Badge>
    )
  }
  if (state === "rejected") {
    return (
      <Badge variant="destructive" className="font-normal">
        Rejected
      </Badge>
    )
  }
  return (
    <Badge variant="outline" className="font-normal">
      {state ? state[0].toUpperCase() + state.slice(1) : state}
    </Badge>
  )
}

function ActionControls({
  kind,
  draft,
  busy,
  error,
  onReady,
  onMerge,
  onReasonAction,
}: {
  kind: "pr" | "issue"
  draft: boolean | null
  busy: string | null
  error: string | null
  onReady?: () => void
  onMerge?: () => void
  onReasonAction: (reason: string) => void
}) {
  const [asking, setAsking] = React.useState(false)
  const [reason, setReason] = React.useState("")
  const [localError, setLocalError] = React.useState<string | null>(null)
  const verb = kind === "pr" ? "Reject" : "Close"
  const confirmLabel = kind === "pr" ? "Confirm reject" : "Confirm close"

  const submitReason = (e: React.FormEvent) => {
    e.preventDefault()
    if (!reason.trim()) {
      setLocalError("Write a reason first.")
      return
    }
    setLocalError(null)
    onReasonAction(reason.trim())
  }

  return (
    <div className="space-y-2 pt-1">
      <div className="flex flex-wrap items-center gap-2">
        {kind === "pr" && draft && onReady && (
          <Button size="sm" variant="outline" disabled={busy !== null} onClick={onReady}>
            {busy === "ready" ? "Marking ready…" : "Mark ready"}
          </Button>
        )}
        {kind === "pr" && onMerge && (
          <Button
            size="sm"
            disabled={busy !== null || draft === true}
            title={draft ? "Mark ready before merging" : undefined}
            onClick={onMerge}
          >
            {busy === "merge" ? "Merging…" : "Merge"}
          </Button>
        )}
        {!asking && (
          <Button
            size="sm"
            variant="outline"
            disabled={busy !== null}
            onClick={() => {
              setAsking(true)
              setLocalError(null)
            }}
          >
            {verb}
          </Button>
        )}
      </div>
      {asking && (
        <form onSubmit={submitReason} className="flex flex-wrap items-center gap-2" aria-label={`${verb} reason`}>
          <Input
            aria-label="Reason"
            placeholder={`Reason to ${verb.toLowerCase()}…`}
            className="h-8 min-w-0 flex-1 text-sm sm:max-w-sm"
            value={reason}
            onChange={(e) => {
              setReason(e.target.value)
              if (localError) setLocalError(null)
            }}
            disabled={busy !== null}
          />
          <Button type="submit" size="sm" variant="destructive" disabled={busy !== null}>
            {busy === "reject" || busy === "close" ? "Saving…" : confirmLabel}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={busy !== null}
            onClick={() => {
              setAsking(false)
              setReason("")
              setLocalError(null)
            }}
          >
            Cancel
          </Button>
        </form>
      )}
      {(localError || error) && (
        <p role="alert" className="text-xs text-destructive">
          {localError ?? error}
        </p>
      )}
    </div>
  )
}

function Proposals({
  data,
  factoryId,
  onReload,
}: {
  data: Improvement["proposals"]
  factoryId: string
  onReload: (refresh?: boolean) => Promise<void>
}) {
  const [busyKey, setBusyKey] = React.useState<{ id: string; action: string } | null>(null)
  const [errors, setErrors] = React.useState<Record<string, string>>({})

  const act = async (item: ProposalItem, action: "ready" | "merge" | "reject" | "close", reason?: string) => {
    setBusyKey({ id: item.id, action })
    setErrors((e) => {
      const next = { ...e }
      delete next[item.id]
      return next
    })
    try {
      await post(`/api/factories/${factoryId}/proposals`, {
        id: item.id,
        repo: item.repo,
        number: item.number,
        kind: item.kind,
        action,
        ...(reason !== undefined ? { reason } : {}),
      })
      await onReload(false)
    } catch (e) {
      setErrors((prev) => ({ ...prev, [item.id]: (e as Error).message }))
    } finally {
      setBusyKey(null)
    }
  }

  return (
    <section className="space-y-3" aria-labelledby="proposals-heading" data-testid="proposals-section">
      <SectionHead id="proposals-heading" title="Proposals">
        Improve-agent proposals from <code className="font-mono text-xs">scores/improvements.jsonl</code> with live
        GitHub state. Rejections and closures log to <code className="font-mono text-xs">scores/decisions.jsonl</code>.
      </SectionHead>
      <Warnings title="Some proposals could not be read from GitHub" items={data.errors} />
      {data.items.length ? (
        <ul className="divide-y rounded-lg border">
          {data.items.map((p) => {
            const date = shortDate(p.at)
            const open = p.live_state === "open"
            return (
              <li
                key={p.id}
                data-testid="proposal"
                data-proposal-state={p.live_state}
                data-proposal-kind={p.kind}
                className="space-y-2 px-4 py-3 text-sm"
              >
                <div className="flex flex-wrap items-start gap-2">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      {p.kind === "pr" ? (
                        <GitPullRequestIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                      ) : (
                        <CircleDotIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                      )}
                      <a
                        href={p.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 font-medium break-words underline-offset-4 hover:underline"
                      >
                        {p.title}
                        <ExternalLinkIcon className="size-3 shrink-0 text-muted-foreground" aria-hidden />
                      </a>
                    </div>
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                      {stateBadge(p.live_state, p.draft)}
                      <Badge variant="outline" className="font-normal">
                        {p.category}
                      </Badge>
                      <span className="font-mono">
                        {p.repo}
                        {p.number != null ? `#${p.number}` : ""}
                      </span>
                      {date && <time dateTime={p.at}>{date}</time>}
                      {p.stale && <span className="text-amber-700 dark:text-amber-400">cached ledger state</span>}
                    </div>
                  </div>
                </div>
                {p.evidence.length > 0 && (
                  <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
                    {p.evidence.map((ev, i) => (
                      <li key={i} className="break-words">
                        {ev}
                      </li>
                    ))}
                  </ul>
                )}
                {open && p.number != null && (
                  <ActionControls
                    kind={p.kind}
                    draft={p.draft}
                    busy={busyKey?.id === p.id ? busyKey.action : null}
                    error={errors[p.id] ?? null}
                    onReady={p.kind === "pr" ? () => void act(p, "ready") : undefined}
                    onMerge={p.kind === "pr" ? () => void act(p, "merge") : undefined}
                    onReasonAction={(reason) => void act(p, p.kind === "pr" ? "reject" : "close", reason)}
                  />
                )}
              </li>
            )
          })}
        </ul>
      ) : (
        <Empty>{withCode(data.missing ?? "No improve-agent proposals yet.")}</Empty>
      )}
    </section>
  )
}

function Dreaming({
  data,
  factoryId,
  onReload,
}: {
  data: Improvement["dreaming"]
  factoryId: string
  onReload: (refresh?: boolean) => Promise<void>
}) {
  const [busyKey, setBusyKey] = React.useState<{ number: number; action: string } | null>(null)
  const [errors, setErrors] = React.useState<Record<number, string>>({})

  const act = async (item: DreamingItem, action: "ready" | "merge" | "reject", reason?: string) => {
    setBusyKey({ number: item.number, action })
    setErrors((e) => {
      const next = { ...e }
      delete next[item.number]
      return next
    })
    try {
      await post(`/api/factories/${factoryId}/dreaming`, {
        repo: item.repo,
        number: item.number,
        action,
        ...(reason !== undefined ? { reason } : {}),
      })
      await onReload(false)
    } catch (e) {
      setErrors((prev) => ({ ...prev, [item.number]: (e as Error).message }))
    } finally {
      setBusyKey(null)
    }
  }

  return (
    <section className="space-y-3" aria-labelledby="dreaming-heading" data-testid="dreaming-section">
      <SectionHead id="dreaming-heading" title="Dreaming">
        {data.repo ? (
          <>
            Open and recent <code className="font-mono text-xs">dream/*</code> pull requests from{" "}
            <span className="font-mono text-xs">{data.repo}</span>.
          </>
        ) : (
          <>
            Open and recent <code className="font-mono text-xs">dream/*</code> pull requests from the factory brain.
          </>
        )}
      </SectionHead>
      <Warnings title="Could not read dreaming pull requests" items={data.errors} />
      {data.items.length ? (
        <ul className="divide-y rounded-lg border">
          {data.items.map((p) => {
            const date = shortDate(p.updated_at ?? p.created_at)
            const open = p.state === "open"
            return (
              <li
                key={`${p.repo}#${p.number}`}
                data-testid="dream-pr"
                data-dream-state={p.state}
                className="space-y-2 px-4 py-3 text-sm"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <GitPullRequestIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                    <a
                      href={p.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 font-medium break-words underline-offset-4 hover:underline"
                    >
                      {p.title}
                      <ExternalLinkIcon className="size-3 shrink-0 text-muted-foreground" aria-hidden />
                    </a>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                    {stateBadge(p.state, p.draft)}
                    <span className="font-mono">{p.branch}</span>
                    <span className="font-mono">
                      {p.repo}#{p.number}
                    </span>
                    {date && <time dateTime={p.updated_at ?? p.created_at ?? undefined}>{date}</time>}
                  </div>
                </div>
                {open && (
                  <ActionControls
                    kind="pr"
                    draft={p.draft}
                    busy={busyKey?.number === p.number ? busyKey.action : null}
                    error={errors[p.number] ?? null}
                    onReady={() => void act(p, "ready")}
                    onMerge={() => void act(p, "merge")}
                    onReasonAction={(reason) => void act(p, "reject", reason)}
                  />
                )}
              </li>
            )
          })}
        </ul>
      ) : (
        <Empty>{withCode(data.missing ?? "No dreaming pull requests yet.")}</Empty>
      )}
    </section>
  )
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
  if (d === "reject") return "Rejected"
  if (d === "close") return "Closed"
  if (d === "answer") return ctx.answer ? `Answered ${text(ctx.answer)}` : "Answered"
  return d ? d[0].toUpperCase() + d.slice(1) : text(r.kind) || "Decision"
}

function targetLink(r: Decision): { label: string; url: string | null } {
  const repo = text(r.repo)
  const target = text(r.target)
  const n = target.match(/^#(\d+)$/)?.[1]
  const ctx = (r.context && typeof r.context === "object" ? r.context : {}) as Record<string, unknown>
  const ctxUrl = typeof ctx.url === "string" && ctx.url.startsWith("https://github.com/") ? ctx.url : null
  return {
    label: `${repo.split("/").pop() ?? repo}${target}`,
    url: ctxUrl ?? (repo && n ? `https://github.com/${repo}/issues/${n}` : null),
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
        Every approval, rejection, closure, and answer, newest first, from{" "}
        <code className="font-mono text-xs">scores/decisions.jsonl</code> and any authorized local private ledger
        {data.total != null && data.total > data.records.length
          ? `: the latest ${data.records.length} of ${data.total}.`
          : "."}
      </SectionHead>
      {data.private_error && <Warnings title="Local private ledger" items={[data.private_error]} />}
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
