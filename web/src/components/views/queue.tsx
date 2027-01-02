// Queue: a factory's ranked `hq feed`, grouped by board column, the board read right to left
// so what needs a person comes first. Each issue shows one row with its unified stage, all linked sessions,
// linked pull request and live worktree controls, and the one primary action its state calls for; the rest sit in a menu.
import * as React from "react"

import { StatusIcon } from "@/components/app-sidebar"
import { PullRequestChip, SessionChip, StageBadge, WorktreeLinks } from "@/components/issue-links"
import { ReviewStateBadge, ReviewStateWarnings } from "@/components/review-state-badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Input } from "@/components/ui/input"
import { Item, ItemActions, ItemContent, ItemDescription, ItemMedia, ItemTitle } from "@/components/ui/item"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  matchReviewState,
  openT3,
  post,
  stopHeadline,
  threadPath,
  type ChatBackend,
  type Factory,
  type FeedItem,
  type IssueSession,
  type PullRequestRef,
  type ReviewStateItem,
  type ReviewStateList,
  type State,
  type ViewData,
} from "@/lib/api"
import {
  chatToSession,
  copyText,
  resolveQueueStage,
  sessionShortLabel,
  sortIssueSessions,
  STAGE_LABELS,
  threadToSession,
} from "@/lib/sessions"
import { cn } from "@/lib/utils"
import {
  CircleDotIcon,
  CopyIcon,
  ExternalLinkIcon,
  FolderGit2Icon,
  GitPullRequestIcon,
  InboxIcon,
  MessageSquareIcon,
  MoreHorizontalIcon,
  PlayIcon,
  TerminalIcon,
} from "lucide-react"
import { Loaded, ReadAt, RefreshButton, useJSON, Warnings } from "./page"

type LocalRun = { repo: string; slug: string; run: FeedItem["run"] }
type Queue = { columns: string[]; items: FeedItem[]; local_runs: LocalRun[]; errors: string[]; read_at?: string }

export type QueueActions = {
  onOpen: (id: string) => void
  onStart: (target: string, factory: string) => Promise<void>
  onSpec?: (target: string, factory: string) => Promise<void>
}

/** What each board column means, from the labels and pull request state `hq board` reads. */
const MEANS: Record<string, string> = {
  Review: "Labelled for review, or a pull request is ready.",
  "In Progress": "Being built: labelled in progress, or a draft pull request is open.",
  Ready: "Labelled ready for an agent (ready-for-agent or status:todo).",
  Next: "Up next on the roadmap, in its order.",
  Backlog: "Open, not yet marked ready.",
}

const SESSION_LINE: Record<string, string> = {
  new: "Starting in hq web",
  running: "Running in hq web",
  waiting: "Waiting for your answer in hq web",
  idle: "Session open in hq web",
  closed: "Session closed",
  finished: "Finished in hq web",
  cancelled: "Cancelled in hq web",
  failed: "Failed in hq web",
  stale: "Stopped, with no stop recorded",
}

const ref = (i: FeedItem) => (i.kind === "issue" ? `${i.repo}#${i.number}` : `${i.repo} PR #${i.number}`)
const pullUrl = (repo: string, n: number) => `https://github.com/${repo}/pull/${n}`

/** Every linked session on this issue: live `/api/state` sessions merged with server-supplied historical sessions,
 * ordered by consistent click priority (waiting > running with run over chat > newest). */
function sessionsFor(state: State, factory: string, item: FeedItem): IssueSession[] {
  if (item.kind !== "issue") return []
  const issue = ref(item)
  const byId = new Map<string, IssueSession>()
  for (const s of item.sessions ?? []) byId.set(s.id, s)
  const thread = state.threads.find((t) => t.id === issue && (t.factory ?? factory) === factory)
  if (thread) byId.set(thread.id, threadToSession(thread))
  for (const c of state.chats) {
    if (c.issue === issue && c.factory === factory) byId.set(c.id, chatToSession(c))
  }
  return sortIssueSessions([...byId.values()])
}

/** The run in the repo's checkout, as `hq feed` reads it from `.jflow/` and conductor's log. */
function runLine(run: NonNullable<FeedItem["run"]>) {
  // A conductor stop carries its whole question; the row keeps its headline, as the Inbox does.
  const why = run.reason?.includes("The human decides:")
    ? `waits on: ${stopHeadline(run.reason)}`
    : run.reason && `stopped: ${run.reason.split("\n")[0]}`
  return [run.stage && `Run at ${run.stage}`, run.seat, why].filter(Boolean).join(" · ")
}

export function QueueView({ factory, state, actions }: { factory: Factory; state: State; actions: QueueActions }) {
  const [backlog, setBacklog] = React.useState(false)
  const queue = useJSON<ViewData<Queue>>(`/api/factories/${factory.id}/queue${backlog ? "?backlog=1" : ""}`, {
    reloadOnFocus: true,
  })
  const reviewState = useJSON<ReviewStateList>(`/api/factories/${factory.id}/review-state`, {
    reloadOnFocus: true,
  })
  const assessments = reviewState.data?.items ?? []
  const [target, setTarget] = React.useState("")
  const [busy, setBusy] = React.useState<string | null>(null)
  // The last failed action, keyed like `busy`: the toolbar's under the toolbar, a row's in its row.
  const [error, setError] = React.useState<{ key: string; message: string } | null>(null)
  const ids = React.useId()
  const act = async (key: string, fn: () => Promise<void>) => {
    setError(null)
    setBusy(key)
    try {
      await fn()
    } catch (e) {
      setError({ key, message: (e as Error).message })
    } finally {
      setBusy(null)
    }
  }
  const count = queue.data?.items.length

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <Tabs value={backlog ? "backlog" : "feed"} onValueChange={(v) => setBacklog(v === "backlog")}>
          <TabsList data-testid="backlog-toggle">
            <TabsTrigger value="feed">Feed</TabsTrigger>
            <TabsTrigger value="backlog">With Backlog</TabsTrigger>
          </TabsList>
        </Tabs>
        <RefreshButton
          loading={queue.loading || reviewState.loading}
          onClick={() => {
            void queue.reload(true)
            void reviewState.reload(true)
          }}
        />
        <ReadAt at={queue.data?.read_at} />
        {count !== undefined && (
          <span className="text-xs text-muted-foreground tabular-nums" data-testid="queue-count">
            {count} {count === 1 ? "item" : "items"}
          </span>
        )}
        <form
          className="flex w-full gap-2 sm:ml-auto sm:w-auto"
          onSubmit={(e) => {
            e.preventDefault()
            if (target.trim()) act("form:start", () => actions.onStart(target.trim(), factory.id))
          }}
        >
          <Input
            aria-label="Issue to run in this factory"
            placeholder="Any issue: repo#N"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            className="h-8 min-w-0 flex-1 sm:w-44 sm:flex-none"
          />
          <Button type="submit" size="sm" disabled={!target.trim() || busy !== null}>
            <PlayIcon /> {busy === "form:start" ? "Starting…" : "Start run"}
          </Button>
          {actions.onSpec && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={!target.trim() || busy !== null}
              onClick={() => act("form:spec", () => actions.onSpec!(target.trim(), factory.id))}
              aria-label="Spec in session"
            >
              <MessageSquareIcon /> <span className="hidden sm:inline">Spec in session</span>
            </Button>
          )}
        </form>
      </div>

      {error?.key.startsWith("form:") && (
        <p role="alert" className="text-sm text-destructive">
          {error.message}
        </p>
      )}

      <Loaded state={queue}>
        {(data) => {
          const gate = data.columns[0]
          const order = [...data.columns, ...data.items.map((i) => i.column).filter((c) => !data.columns.includes(c))]
          const groups = [...new Set(order)]
            .map((column) => ({ column, items: data.items.filter((i) => i.column === column) }))
            .filter((g) => g.items.length)
          return (
            <>
              <Warnings title="Some repos could not be read" items={data.errors} />
              {groups.map((g, gi) => (
                <section
                  key={g.column}
                  aria-labelledby={`${ids}-col-${gi}`}
                  className="space-y-1"
                  data-testid="queue-column"
                >
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    <h2 id={`${ids}-col-${gi}`} className="text-sm font-semibold">
                      {g.column}{" "}
                      <span className="font-normal text-muted-foreground tabular-nums">{g.items.length}</span>
                    </h2>
                    <p className="text-xs text-muted-foreground">
                      {g.column === gate ? "Waiting on a person: decide on GitHub." : MEANS[g.column]}
                    </p>
                  </div>
                  <ul className="-mx-3">
                    {g.items.map((i) => (
                      <QueueRow
                        key={ref(i)}
                        item={i}
                        assessment={matchReviewState(i, assessments)}
                        factoryId={factory.id}
                        backend={state.chat_backend}
                        gate={g.column === gate}
                        sessions={sessionsFor(state, factory.id, i)}
                        busy={busy}
                        error={error?.key.startsWith(`${ref(i)}:`) ? error.message : null}
                        onError={(message) => setError({ key: `${ref(i)}:worktree`, message })}
                        onOpen={actions.onOpen}
                        onAct={(key, fn) => act(key, fn)}
                        onStart={() => actions.onStart(ref(i), factory.id)}
                        onSpec={actions.onSpec && (() => actions.onSpec!(ref(i), factory.id))}
                      />
                    ))}
                  </ul>
                </section>
              ))}
              {!groups.length && (
                <Empty className="border py-12" data-testid="empty">
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <InboxIcon />
                    </EmptyMedia>
                    <EmptyTitle>Nothing in the queue</EmptyTitle>
                    <EmptyDescription>
                      {backlog
                        ? "No open issues or pull requests in this factory's repos."
                        : "Issues show here once they are labelled ready, next, in progress or for review, or wait on a person. With Backlog shows the rest."}
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              )}
              {data.local_runs.length > 0 && (
                <section aria-labelledby={`${ids}-local`} className="space-y-1">
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    <h2 id={`${ids}-local`} className="text-sm font-semibold">
                      Runs in local checkouts{" "}
                      <span className="font-normal text-muted-foreground tabular-nums">{data.local_runs.length}</span>
                    </h2>
                    <p className="text-xs text-muted-foreground">Open .jflow runs that no issue here names.</p>
                  </div>
                  <ul className="-mx-3" aria-label="Runs in local checkouts">
                    {data.local_runs.map((r) => (
                      <li key={`${r.repo}/${r.slug}`}>
                        <Item size="sm" className="py-2">
                          <ItemMedia variant="icon" className="text-muted-foreground">
                            <TerminalIcon />
                          </ItemMedia>
                          <ItemContent className="min-w-0 gap-0.5">
                            <ItemTitle className="font-mono text-xs">.jflow/{r.slug}</ItemTitle>
                            <ItemDescription className="text-xs">
                              {[r.repo, r.run && runLine(r.run)].filter(Boolean).join(" · ")}
                            </ItemDescription>
                          </ItemContent>
                        </Item>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </>
          )
        }}
      </Loaded>
    </div>
  )
}

function QueueRow({
  item: i,
  assessment,
  factoryId,
  backend,
  gate,
  sessions,
  busy,
  error,
  onError,
  onOpen,
  onAct,
  onStart,
  onSpec,
}: {
  item: FeedItem
  assessment: ReviewStateItem | null
  factoryId: string
  backend?: ChatBackend
  gate: boolean
  sessions: IssueSession[]
  busy: string | null
  error: string | null
  onError: (msg: string) => void
  onOpen: (id: string) => void
  onAct: (key: string, fn: () => Promise<void>) => void
  onStart: () => Promise<void>
  onSpec?: () => Promise<void>
}) {
  const r = ref(i)
  const issue = i.kind === "issue"
  const primarySession = sessions[0] ?? null
  const stage = resolveQueueStage(i, sessions, gate)
  const prs: PullRequestRef[] =
    i.pull_requests ??
    (issue
      ? (i.pulls ?? []).map((n) => ({
          number: n,
          url: pullUrl(i.repo, n),
          state: "open",
          draft: i.column !== "Review",
          merged: false,
        }))
      : [])
  const review = (!issue && !i.draft) || i.column === "Review" || prs.some((p) => p.state === "open" && !p.draft)
  const reviewUrl = issue && prs.length === 1 ? prs[0].url : i.url
  const hasWaitingOrRunning =
    !!primarySession &&
    (primarySession.status === "waiting" ||
      primarySession.status === "running" ||
      primarySession.status === "new" ||
      primarySession.active)
  const hasOpenChat = !!primarySession && primarySession.kind === "chat" && primarySession.status === "idle"
  const hasRunningRun = sessions.some((s) => s.kind === "run" && (s.active || ["new", "running", "waiting"].includes(s.status)))
  const canStart = issue && !gate && (i.column === "Ready" || i.column === "In Progress") && !hasRunningRun
  // Primary CTA: waiting/running session first, then gate/review, then an open idle chat, then Start run or Spec.
  const primary = hasWaitingOrRunning
    ? "open"
    : gate
      ? "decide"
      : review
        ? "review"
        : hasOpenChat
          ? "open"
          : !issue
            ? null
            : canStart && !i.run
              ? "start"
              : canStart
                ? null
                : "spec"

  const chipSessions = primary === "open" ? sessions.slice(1) : sessions
  const facts = [
    r,
    !issue && i.draft ? "draft" : null,
    i.assignees?.length ? `assigned to ${i.assignees.join(", ")}` : null,
  ].filter(Boolean)
  const disabled = busy !== null
  const worktree = issue ? i.worktree : null
  const isT3 = backend?.backend === "t3"

  const openWorktreeInT3 = async () => {
    const tab = backend?.open_mode === "desktop" ? null : window.open("about:blank", "_blank")
    if (tab) tab.opener = null
    try {
      const found = await post<{ url: string }>(`${threadPath(r)}/t3`, { factory: factoryId })
      openT3(found.url, tab)
    } catch (e) {
      tab?.close()
      onError((e as Error).message)
    }
  }

  return (
    <li data-testid="item" data-issue={issue ? r : undefined}>
      <Item size="sm" className="items-start py-2.5">
        <ItemMedia variant="icon" className={cn("mt-0.5", primarySession?.status !== "waiting" && "text-muted-foreground")}>
          {primarySession ? <StatusIcon status={primarySession.status} /> : issue ? <CircleDotIcon /> : <GitPullRequestIcon />}
        </ItemMedia>
        <ItemContent className="min-w-0 gap-1">
          <ItemTitle className="w-full flex-wrap items-center gap-x-2 gap-y-0.5">
            {i.column === "Next" && i.order ? (
              <span className="text-muted-foreground tabular-nums" aria-label={`Order ${i.order}`}>
                {i.order}.
              </span>
            ) : null}
            <span className="line-clamp-2">{i.title}</span>
            <StageBadge stage={stage} label={STAGE_LABELS[stage]} />
            {assessment && <ReviewStateBadge assessment={assessment} />}
          </ItemTitle>
          <ItemDescription className="text-xs">{facts.join(" · ")}</ItemDescription>
          {assessment && <ReviewStateWarnings assessment={assessment} compact />}
          {primarySession && (
            <p
              className={cn(
                "text-xs",
                primarySession.status === "waiting" ? "text-amber-700 dark:text-amber-400" : "text-muted-foreground",
              )}
            >
              {primarySession.status === "waiting" && primarySession.question
                ? primarySession.kind === "run"
                  ? stopHeadline(primarySession.question)
                  : primarySession.question
                : primarySession.kind === "run" && primarySession.active && primarySession.step
                  ? `Running ${primarySession.step} in hq web`
                  : (SESSION_LINE[primarySession.status] ?? primarySession.status)}
            </p>
          )}
          {i.run && runLine(i.run) && (
            <p className="line-clamp-2 text-xs text-muted-foreground" title={i.run.reason ?? undefined}>
              {runLine(i.run)}
            </p>
          )}
          {issue && (chipSessions.length > 0 || prs.length > 0 || !!worktree) && (
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5" data-testid="row-links">
              {chipSessions.map((s) => (
                <SessionChip key={s.id} session={s} onOpen={onOpen} />
              ))}
              {prs.map((pr) => (
                <PullRequestChip key={pr.number} pr={pr} />
              ))}
              {worktree && (
                <WorktreeLinks
                  issueId={r}
                  factory={factoryId}
                  worktree={worktree}
                  backend={backend}
                  onError={onError}
                />
              )}
            </div>
          )}
          {error && (
            <p role="alert" className="text-xs text-destructive">
              {error}
            </p>
          )}
        </ItemContent>
        <ItemActions className="gap-1 self-start">
          {primary === "open" && primarySession && (
            <Button
              size="sm"
              data-testid="queue-primary"
              variant={primarySession.status === "waiting" ? "default" : "outline"}
              onClick={() => onOpen(primarySession.id)}
            >
              {primarySession.status === "waiting" ? "Answer" : "Open session"}
              <span className="sr-only"> for {r}</span>
            </Button>
          )}
          {primary === "decide" && (
            <Button size="sm" variant="outline" asChild>
              <a href={i.url} target="_blank" rel="noreferrer">
                Decide <span className="sr-only">{r} on GitHub</span>
                <ExternalLinkIcon aria-hidden />
              </a>
            </Button>
          )}
          {primary === "review" && (
            <Button size="sm" variant="outline" asChild>
              <a href={reviewUrl} target="_blank" rel="noreferrer">
                Review <span className="sr-only">{r} on GitHub</span>
                <ExternalLinkIcon aria-hidden />
              </a>
            </Button>
          )}
          {primary === "start" && (
            <Button size="sm" variant="outline" disabled={disabled} onClick={() => onAct(`${r}:start`, onStart)}>
              <PlayIcon /> {busy === `${r}:start` ? "Starting…" : "Start run"}
              <span className="sr-only"> on {r}</span>
            </Button>
          )}
          {primary === "spec" && onSpec && (
            <Button size="sm" variant="outline" disabled={disabled} onClick={() => onAct(`${r}:spec`, onSpec)}>
              <MessageSquareIcon /> {busy === `${r}:spec` ? "Opening…" : "Spec in session"}
              <span className="sr-only"> for {r}</span>
            </Button>
          )}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="icon" variant="ghost" className="size-8 text-muted-foreground" aria-label={`More for ${r}`}>
                <MoreHorizontalIcon />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-60">
              {sessions.map((s) => (
                <DropdownMenuItem key={s.id} onSelect={() => onOpen(s.id)}>
                  {s.kind === "run" ? <TerminalIcon /> : <MessageSquareIcon />}
                  <span className="truncate">{sessionShortLabel(s)}</span>
                </DropdownMenuItem>
              ))}
              {sessions.length > 0 && <DropdownMenuSeparator />}
              {canStart && primary !== "start" && (
                <DropdownMenuItem disabled={disabled} onSelect={() => onAct(`${r}:start`, onStart)}>
                  <PlayIcon /> Continue run
                </DropdownMenuItem>
              )}
              {issue && onSpec && primary !== "spec" && (
                <DropdownMenuItem disabled={disabled} onSelect={() => onAct(`${r}:spec`, onSpec)}>
                  <MessageSquareIcon /> Spec in session
                </DropdownMenuItem>
              )}
              {worktree && isT3 && (
                <DropdownMenuItem onSelect={() => void openWorktreeInT3()}>
                  <FolderGit2Icon /> Open worktree in T3 Code
                </DropdownMenuItem>
              )}
              {worktree && (
                <DropdownMenuItem onSelect={() => void copyText(worktree.path)}>
                  <CopyIcon /> Copy worktree path
                </DropdownMenuItem>
              )}
              {prs.map((pr) => (
                <DropdownMenuItem key={`pr-${pr.number}`} asChild>
                  <a href={pr.url} target="_blank" rel="noopener noreferrer">
                    <GitPullRequestIcon /> Open PR #{pr.number} on GitHub
                  </a>
                </DropdownMenuItem>
              ))}
              {issue && <DropdownMenuSeparator />}
              <DropdownMenuItem asChild>
                <a href={i.url} target="_blank" rel="noreferrer">
                  <ExternalLinkIcon /> Open on GitHub
                </a>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </ItemActions>
      </Item>
    </li>
  )
}
