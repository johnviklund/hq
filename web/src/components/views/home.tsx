// Home, the page hq web opens on: start a session with a factory's conductor, then what waits on you and the
// recent sessions, in one column.
import * as React from "react"

import { StatusIcon } from "@/components/app-sidebar"
import { PermissionSelect, SessionComposer } from "@/components/live-chat"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Item, ItemActions, ItemContent, ItemDescription, ItemMedia, ItemTitle } from "@/components/ui/item"
import { Kbd } from "@/components/ui/kbd"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { useIsMobile } from "@/hooks/use-mobile"
import {
  formatBackend,
  formatSeat,
  stopHeadline,
  STATUS_WORD,
  post,
  waitingChats,
  waitingThreads,
  type ChatBackend,
  type ChatSummary,
  type FeedItem,
  type Inbox as InboxData,
  type PermissionMode,
  type State,
} from "@/lib/api"
import { ArrowRightIcon, CircleCheckIcon, CircleDotIcon, ExternalLinkIcon, FactoryIcon, GitPullRequestIcon } from "lucide-react"
import { Page, ReadAt, RefreshButton, Warnings, type JSONState } from "./page"

const RECENT = 6

export function Home({
  state,
  inbox,
  backend,
  permissions,
  onPermissionsChange,
  onCreated,
  onOpen,
}: {
  state: State
  inbox: JSONState<InboxData>
  backend?: ChatBackend
  permissions: PermissionMode
  onPermissionsChange: (mode: PermissionMode) => void
  onCreated: (session: ChatSummary) => void
  onOpen: (id: string) => void
}) {
  const skip = new Set([
    ...waitingThreads(state).map((t) => t.id),
    ...waitingChats(state).map((c) => c.id),
  ])
  return (
    <Page
      trail={["Home"]}
      // The session page's composer insets (p-3 md:p-4), so opening a session keeps the column where it was.
      width="max-w-3xl"
      pad="px-3 py-4 md:px-4 md:py-6"
      actions={
        <>
          <ReadAt at={inbox.data?.read_at} />
          <RefreshButton loading={inbox.loading} onClick={() => void inbox.reload(true)} />
        </>
      }
    >
      <Start state={state} backend={backend} permissions={permissions} onPermissionsChange={onPermissionsChange} onCreated={onCreated} />
      <NeedsYou state={state} inbox={inbox} onOpen={onOpen} />
      {(inbox.data || inbox.error) && <Recent state={state} skip={skip} onOpen={onOpen} />}
    </Page>
  )
}

/** The composer: pick the factory and permissions in its bar; the first message makes the session. */
function Start({
  state,
  backend,
  permissions,
  onPermissionsChange,
  onCreated,
}: {
  state: State
  backend?: ChatBackend
  permissions: PermissionMode
  onPermissionsChange: (mode: PermissionMode) => void
  onCreated: (session: ChatSummary) => void
}) {
  const { factories } = state
  const isMobile = useIsMobile()
  const active = factories.find((f) => f.active) ?? factories[0]
  const [factory, setFactory] = React.useState<string | undefined>(active?.id)
  React.useEffect(() => {
    if (!factory && active) setFactory(active.id)
  }, [factory, active])
  const chosen = factories.find((f) => f.id === factory)
  const seat = formatSeat(chosen?.seat)
  return (
    <section aria-labelledby="start-title" className="space-y-4 pt-4 md:pt-10">
      <div className="space-y-1">
        <h1 id="start-title" className="text-2xl font-semibold tracking-tight text-balance">
          Start a session
        </h1>
        <p className="text-sm text-muted-foreground">Talk to a factory's conductor to write a spec or triage an issue.</p>
      </div>
      {backend?.backend === "off" && (
        <Alert data-testid="chats-off">
          <AlertDescription>{backend.notice}</AlertDescription>
        </Alert>
      )}
      <SessionComposer
        key={isMobile ? "phone" : "desk"}
        autoFocus={!isMobile}
        disabled={!factory || backend?.backend === "off"}
        placeholder={chosen ? `Message ${chosen.name}'s conductor` : "Pick a factory first"}
        hint={seat && <span data-testid="chat-seat">{seat}</span>}
        onSend={async (text) => onCreated(await post<ChatSummary>("/api/chats", { factory, text, permissions }))}
        toolbar={
          <>
            <Select value={factory} onValueChange={setFactory}>
              <SelectTrigger
                size="sm"
                aria-label="Factory"
                data-testid="factory-switcher"
                className="h-8 border-0 bg-transparent text-xs shadow-none hover:bg-muted dark:bg-transparent"
              >
                <FactoryIcon className="size-3.5" />
                <SelectValue placeholder="Pick a factory" />
              </SelectTrigger>
              <SelectContent>
                {factories.map((f) => (
                  <SelectItem key={f.id} value={f.id}>
                    {f.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <PermissionSelect
              value={permissions}
              onChange={onPermissionsChange}
              compact
              className="min-w-0 border-0 bg-transparent shadow-none hover:bg-muted dark:bg-transparent"
            />
          </>
        }
      />
      <div className="flex items-center gap-3 text-xs text-muted-foreground">
        {chosen && (
          <span className="min-w-0 truncate" title={chosen.root}>
            {chosen.root} · {formatBackend(backend)}
          </span>
        )}
        <span className="ml-auto hidden shrink-0 items-center gap-1 md:flex">
          <Kbd>Enter</Kbd> sends, <Kbd>Shift</Kbd>
          <Kbd>Enter</Kbd> adds a line
        </span>
      </div>
    </section>
  )
}

function SectionHead({ id, title, count, children }: { id?: string; title: string; count?: number; children?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2">
      <h2 id={id} className="text-sm font-semibold">
        {title}
      </h2>
      {count !== undefined && count > 0 && (
        <Badge variant="secondary" className="tabular-nums">
          {count}
        </Badge>
      )}
      <div className="ml-auto">{children}</div>
    </div>
  )
}

/** A row's second line: its parts with a dot between them; empty parts drop out. */
export function Meta({ parts }: { parts: React.ReactNode[] }) {
  const shown = parts.filter(Boolean)
  return (
    <ItemDescription className="flex flex-wrap items-center gap-x-1.5 text-xs">
      {shown.map((p, i) => (
        <React.Fragment key={i}>
          {i > 0 && <span aria-hidden>·</span>}
          {p}
        </React.Fragment>
      ))}
    </ItemDescription>
  )
}

const factoryName = (state: State, id: string | null | undefined) => state.factories.find((f) => f.id === id)?.name ?? id ?? ""
const ref = (i: FeedItem) => `${i.repo}#${i.number}`

/** Sessions waiting for your answer, then the GitHub items waiting on you: the Inbox's own data, as one list. */
function NeedsYou({
  state,
  inbox,
  onOpen,
}: {
  state: State
  inbox: { data: InboxData | null; error: string | null }
  onOpen: (id: string) => void
}) {
  const data = inbox.data
  const threads = waitingThreads(state)
  const chats = waitingChats(state)
  const count = data ? threads.length + chats.length + data.items.length : undefined
  const many = state.factories.length > 1
  return (
    <section aria-labelledby="needs-title" className="space-y-3 pt-6">
      <SectionHead id="needs-title" title="Needs you" count={count}>
        <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => onOpen("inbox")}>
          Inbox <ArrowRightIcon />
        </Button>
      </SectionHead>
      {inbox.error ? (
        <Warnings title="Could not read what waits on you" items={[inbox.error]} />
      ) : !data ? (
        <div className="space-y-px overflow-hidden rounded-lg border">
          {[0, 1].map((i) => (
            <div key={i} className="flex items-center gap-3 p-3">
              <Skeleton className="size-4 rounded-full" />
              <div className="flex-1 space-y-1.5">
                <Skeleton className="h-3.5 w-2/5" />
                <Skeleton className="h-3 w-3/5" />
              </div>
            </div>
          ))}
        </div>
      ) : count === 0 ? (
        <>
          <Warnings title="Some of GitHub could not be read" items={data.errors} />
          <Empty className="border p-8" data-testid="empty">
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <CircleCheckIcon />
              </EmptyMedia>
              <EmptyTitle className="text-sm">Nothing waits on you</EmptyTitle>
              <EmptyDescription className="text-xs">
                Sessions that stop for your answer and issues assigned to you show up here.
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        </>
      ) : (
        <>
          <Warnings title="Some of GitHub could not be read" items={data.errors} />
          <div role="list" aria-label="Needs you" data-testid="needs-you" className="divide-y overflow-hidden rounded-lg border">
            {threads.map((t) => (
              <Item key={t.id} role="listitem" className="rounded-none" data-testid="waiting-session">
                <ItemMedia variant="icon" className="text-amber-600 dark:text-amber-500">
                  <StatusIcon status={t.status} />
                </ItemMedia>
                <ItemContent className="min-w-0">
                  <ItemTitle className="line-clamp-1">{stopHeadline(t.question)}</ItemTitle>
                  <Meta parts={[<span className="font-mono">{t.id}</span>, many && factoryName(state, t.factory)]} />
                </ItemContent>
                <ItemActions>
                  <Button size="sm" onClick={() => onOpen(t.id)}>
                    Answer
                  </Button>
                </ItemActions>
              </Item>
            ))}
            {chats.map((c) => (
              <Item key={c.id} role="listitem" className="rounded-none" data-testid="waiting-session">
                <ItemMedia variant="icon" className="text-amber-600 dark:text-amber-500">
                  <StatusIcon status={c.status} />
                </ItemMedia>
                <ItemContent className="min-w-0">
                  <ItemTitle className="line-clamp-1">{c.question || c.title}</ItemTitle>
                  <Meta parts={[c.question ? c.title : c.issue, many && factoryName(state, c.factory)]} />
                </ItemContent>
                <ItemActions>
                  <Button size="sm" onClick={() => onOpen(c.id)}>
                    Answer
                  </Button>
                </ItemActions>
              </Item>
            ))}
            {data.items.map((i) => (
              <Item key={`${i.factory ?? ""}${i.kind}${ref(i)}`} role="listitem" className="rounded-none" data-testid="item">
                <ItemMedia variant="icon" className="text-muted-foreground">
                  {i.kind === "pr" ? <GitPullRequestIcon /> : <CircleDotIcon />}
                </ItemMedia>
                <ItemContent className="min-w-0">
                  <ItemTitle className="line-clamp-1">{i.title}</ItemTitle>
                  <Meta
                    parts={[
                      <span className="font-mono">{i.kind === "pr" ? `${i.repo} PR #${i.number}` : ref(i)}</span>,
                      i.column,
                      many && i.factory && factoryName(state, i.factory),
                    ]}
                  />
                </ItemContent>
                <ItemActions>
                  {i.kind === "issue" && (
                    <Button variant="outline" size="sm" onClick={() => onOpen(ref(i))}>
                      Open
                    </Button>
                  )}
                  {i.url && (
                    <Button variant="ghost" size="icon-sm" asChild>
                      <a href={i.url} target="_blank" rel="noreferrer" aria-label={`Open ${ref(i)} on GitHub`}>
                        <ExternalLinkIcon />
                      </a>
                    </Button>
                  )}
                </ItemActions>
              </Item>
            ))}
          </div>
        </>
      )}
    </section>
  )
}

/** The latest sessions, the ones running first, leaving out those Needs you lists. All of them are under Activity. */
function Recent({ state, skip, onOpen }: { state: State; skip: Set<string>; onOpen: (id: string) => void }) {
  const live = (s: string, active: boolean) => active || s === "running" || s === "waiting"
  const sessions = [
    ...state.chats.map((c) => ({ id: c.id, title: c.title, factory: c.factory as string | null, status: c.status, active: c.active, at: c.updated_at ?? "" })),
    ...state.threads.map((t) => ({ id: t.id, title: t.id, factory: t.factory, status: t.status, active: t.active, at: t.updated_at ?? "" })),
  ]
    .sort((a, b) => (b.at ? Date.parse(b.at) : 0) - (a.at ? Date.parse(a.at) : 0))
    .sort((a, b) => Number(live(b.status, b.active)) - Number(live(a.status, a.active)))
    .filter((s) => !skip.has(s.id))
  if (!sessions.length) return null
  return (
    <section aria-labelledby="recent-title" className="space-y-3 pt-6 pb-10">
      <SectionHead id="recent-title" title="Recent sessions">
        <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => onOpen("activity")}>
          All sessions <ArrowRightIcon />
        </Button>
      </SectionHead>
      <ul data-testid="recent-sessions" className="-mx-3">
        {sessions.slice(0, RECENT).map((s) => (
          <li key={s.id}>
            <Item asChild size="sm" className="py-2 hover:bg-muted/50">
              <button type="button" onClick={() => onOpen(s.id)} className="text-left">
                <ItemMedia variant="icon" className="text-muted-foreground">
                  <StatusIcon status={s.status as Parameters<typeof StatusIcon>[0]["status"]} />
                </ItemMedia>
                <ItemContent className="min-w-0">
                  <ItemTitle className="w-full truncate font-normal">{s.title}</ItemTitle>
                </ItemContent>
                <ItemActions className="text-xs text-muted-foreground">
                  {state.factories.length > 1 && <span className="hidden sm:inline">{factoryName(state, s.factory)}</span>}
                  <span className="w-16 text-right">{STATUS_WORD[s.status] ?? s.status}</span>
                </ItemActions>
              </button>
            </Item>
          </li>
        ))}
      </ul>
    </section>
  )
}
