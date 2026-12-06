// Queue: a factory's ranked `hq feed`, grouped by board column, the board read right to left
// so what needs a person comes first. Each row says what the item is and
// what is happening on it, and offers the one action its column calls for; the rest sit in a menu.
import * as React from "react"

import { StatusIcon } from "@/components/app-sidebar"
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
  stopHeadline,
  type ChatSummary,
  type Factory,
  type FeedItem,
  type State,
  type ThreadSummary,
  type ViewData,
} from "@/lib/api"
import { cn } from "@/lib/utils"
import {
  CircleDotIcon,
  ExternalLinkIcon,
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
  onSpec: (target: string, factory: string) => Promise<void>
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
  finished: "Finished in hq web",
  cancelled: "Cancelled in hq web",
  failed: "Failed in hq web",
  stale: "Stopped, with no stop recorded",
}

const ref = (i: FeedItem) => (i.kind === "issue" ? `${i.repo}#${i.number}` : `${i.repo} PR #${i.number}`)
const pullUrl = (repo: string, n: number) => `https://github.com/${repo}/pull/${n}`

type Session = { id: string; kind: "run" | "chat"; status: ThreadSummary["status"] | ChatSummary["status"] }

/** The issue's session in hq web: its run thread first, else its newest spec session. */
function sessionFor(state: State, factory: string, issue: string): Session | null {
  const thread = state.threads.find((t) => t.id === issue && (t.factory ?? factory) === factory)
  if (thread) return { id: thread.id, kind: "run", status: thread.status }
  const chats = state.chats.filter((c) => c.issue === issue && c.factory === factory)
  chats.sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? ""))
  return chats[0] ? { id: chats[0].id, kind: "chat", status: chats[0].status } : null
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
        <RefreshButton loading={queue.loading} onClick={() => queue.reload(true)} />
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
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!target.trim() || busy !== null}
            onClick={() => act("form:spec", () => actions.onSpec(target.trim(), factory.id))}
            aria-label="Spec in session"
          >
            <MessageSquareIcon /> <span className="hidden sm:inline">Spec in session</span>
          </Button>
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
                        gate={g.column === gate}
                        session={i.kind === "issue" ? sessionFor(state, factory.id, ref(i)) : null}
                        busy={busy}
                        error={error?.key.startsWith(`${ref(i)}:`) ? error.message : null}
                        onOpen={actions.onOpen}
                        onAct={(key, fn) => act(key, fn)}
                        onStart={() => actions.onStart(ref(i), factory.id)}
                        onSpec={() => actions.onSpec(ref(i), factory.id)}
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
  gate,
  session,
  busy,
  error,
  onOpen,
  onAct,
  onStart,
  onSpec,
}: {
  item: FeedItem
  gate: boolean
  session: Session | null
  busy: string | null
  error: string | null
  onOpen: (id: string) => void
  onAct: (key: string, fn: () => Promise<void>) => void
  onStart: () => Promise<void>
  onSpec: () => Promise<void>
}) {
  const r = ref(i)
  const issue = i.kind === "issue"
  // A draft pull request is still being built; any other pull request, and an issue in Review, waits for review.
  const review = (!issue && !i.draft) || i.column === "Review"
  // One linked pull request opens itself; with several, the issue lists them all.
  const reviewUrl = issue && i.pulls?.length === 1 ? pullUrl(i.repo, i.pulls[0]) : i.url
  // A run thread is live until it ends; a spec chat only while a turn runs or waits, since it idles after every turn.
  const live =
    !!session &&
    (session.kind === "run"
      ? !["finished", "cancelled", "failed", "stale"].includes(session.status)
      : ["new", "running", "waiting"].includes(session.status))
  // Start run only where the board says the issue is ready or being built, and no hq web run is live on it; the
  // toolbar's field stays the way to start any issue.
  const canStart = issue && !gate && (i.column === "Ready" || i.column === "In Progress") && !live
  // The one action the row's state calls for: a live session first, then the gate, a review, a run once the issue
  // is ready and none is open in its checkout, else a spec to make it ready.
  const primary = live
    ? "open"
    : gate
      ? "decide"
      : review
        ? "review"
        : !issue
          ? null
          : canStart && !i.run
            ? "start"
            : canStart
              ? null
              : "spec"
  const facts = [
    r,
    issue && i.pulls?.length ? `PR ${i.pulls.map((n) => `#${n}`).join(", ")}` : null,
    !issue && i.draft ? "draft" : null,
    i.assignees?.length ? `assigned to ${i.assignees.join(", ")}` : null,
  ].filter(Boolean)
  const disabled = busy !== null

  return (
    <li data-testid="item">
      <Item size="sm" className="items-start py-2.5">
        <ItemMedia variant="icon" className={cn("mt-0.5", session?.status !== "waiting" && "text-muted-foreground")}>
          {session ? <StatusIcon status={session.status} /> : issue ? <CircleDotIcon /> : <GitPullRequestIcon />}
        </ItemMedia>
        <ItemContent className="min-w-0 gap-0.5">
          <ItemTitle className="w-full">
            {i.column === "Next" && i.order ? (
              <span className="mr-1.5 text-muted-foreground tabular-nums" aria-label={`Order ${i.order}`}>
                {i.order}.
              </span>
            ) : null}
            <span className="line-clamp-2">{i.title}</span>
          </ItemTitle>
          <ItemDescription className="text-xs">{facts.join(" · ")}</ItemDescription>
          {session && (
            <p
              className={cn(
                "text-xs",
                session.status === "waiting" ? "text-amber-700 dark:text-amber-400" : "text-muted-foreground",
              )}
            >
              {SESSION_LINE[session.status] ?? session.status}
            </p>
          )}
          {i.run && runLine(i.run) && (
            <p className="line-clamp-2 text-xs text-muted-foreground" title={i.run.reason ?? undefined}>
              {runLine(i.run)}
            </p>
          )}
          {error && (
            <p role="alert" className="text-xs text-destructive">
              {error}
            </p>
          )}
        </ItemContent>
        <ItemActions className="gap-1 self-start">
          {primary === "open" && session && (
            <Button
              size="sm"
              variant={session.status === "waiting" ? "default" : "outline"}
              onClick={() => onOpen(session.id)}
            >
              {session.status === "waiting" ? "Answer" : "Open session"}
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
          {primary === "spec" && (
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
            <DropdownMenuContent align="end" className="w-52">
              {session && primary !== "open" && (
                <DropdownMenuItem onSelect={() => onOpen(session.id)}>
                  <MessageSquareIcon /> Open session
                </DropdownMenuItem>
              )}
              {canStart && primary !== "start" && (
                <DropdownMenuItem disabled={disabled} onSelect={() => onAct(`${r}:start`, onStart)}>
                  <PlayIcon /> Continue run
                </DropdownMenuItem>
              )}
              {issue && primary !== "spec" && (
                <DropdownMenuItem disabled={disabled} onSelect={() => onAct(`${r}:spec`, onSpec)}>
                  <MessageSquareIcon /> Spec in session
                </DropdownMenuItem>
              )}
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
