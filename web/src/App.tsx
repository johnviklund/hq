import * as React from "react"

import { CardActions } from "@/components/a2ui-card"
import { AppSidebar, StatusIcon } from "@/components/app-sidebar"
import { Chat, Composer, SessionNotFound, useThread } from "@/components/chat"
import { LiveChat } from "@/components/live-chat"
import { FactoryView } from "@/components/views/factory"
import { Activity } from "@/components/views/activity"
import { GlobalSettings } from "@/components/views/global"
import { Inbox } from "@/components/views/inbox"
import { Home } from "@/components/views/home"
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Separator } from "@/components/ui/separator"
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ApiError, closeChat, mineInboxCount, openT3, post, stopHeadline, threadPath, under, VIEWS, waitingChats, waitingThreads, type ChatBackend, type ChatSummary, type Inbox as InboxData, type IssueSession, type PermissionMode, type State, type ThreadSummary, type ViewName } from "@/lib/api"
import { chatToSession, sortIssueSessions } from "@/lib/sessions"
import { closeNotifications, notifyWaitingSession } from "@/lib/notifications"
import { useJSON } from "@/components/views/page"
import { CircleAlertIcon, CircleDotIcon, ExternalLinkIcon, MessageSquareIcon, PlayIcon, SquareIcon } from "lucide-react"

// The selection lives in the URL hash, so a reload opens it again: `#owner/repo/N` for an issue, `#chat/<id>` for a
// session, `#f/<factory>/<view>` for a factory's view, and `#new` (Home), `#inbox`, `#activity` or `#settings`. The
// selection itself is `owner/repo#N`, the session's id, `f:<factory>:<view>` or the global view's name. No hash is
// Home, the start page.
const GLOBAL = ["new", "inbox", "activity", "settings"]
const fromHash = () => {
  const h = window.location.hash
  if (!h || h === "#") return "new"
  if (GLOBAL.includes(h.slice(1))) return h.slice(1)
  const chat = h.match(/^#chat\/(chat_[0-9a-f]+)$/)
  if (chat) return chat[1]
  const view = h.match(/^#f\/([\w-]+)\/(\w+)$/)
  if (view) return `f:${view[1]}:${view[2]}`
  const m = h.match(/^#([\w.-]+\/[\w.-]+)\/(\d+)$/)
  return m ? `${m[1]}#${m[2]}` : "new"
}
const toHash = (id: string) =>
  GLOBAL.includes(id) ? id : id.startsWith("chat_") ? `chat/${id}` : id.startsWith("f:") ? id.replace(/:/g, "/") : id.replace("#", "/")

function Thread({
  id,
  summary,
  factory,
  backend,
  chats,
  onStatus,
  onStart,
  onSpec,
  onOpen,
}: {
  id: string
  summary?: ThreadSummary
  factory?: string | null
  backend?: ChatBackend
  chats: ChatSummary[]
  onStatus: () => void
  onStart: (target: string, factory?: string) => Promise<void>
  onSpec?: (target: string, factory?: string) => Promise<void>
  onOpen: (id: string) => void
}) {
  const { path, timeline } = useThread(id, summary?.factory, factory)
  const [fetched, setFetched] = React.useState<ThreadSummary | null>(null)
  // The sidebar polls every 2 s; a status change here refreshes it at once.
  React.useEffect(() => {
    onStatus()
  }, [timeline.status, onStatus])
  // Fetch thread summary + linked_sessions directly so older runs outside /api/state's cap get factory metadata
  // and any linked live/T3 session (including settled/capped chats) appears in the header switcher.
  React.useEffect(() => {
    if (timeline.notFound) return
    const abort = new AbortController()
    fetch(path, { cache: "no-store", signal: abort.signal })
      .then((res) => (res.ok ? (res.json() as Promise<ThreadSummary>) : null))
      .then((data) => {
        if (!abort.signal.aborted && data) setFetched(data)
      })
      .catch(() => {})
    return () => abort.abort()
  }, [path, timeline.status, timeline.notFound])
  const owner = summary?.factory ?? fetched?.factory // no other factory's chat is offered, and none until this is known
  const existingChat = sortIssueSessions(chats.filter((c) => c.factory === owner).map(chatToSession))[0]
  const linkedChat: IssueSession | undefined = React.useMemo(() => {
    const byId = new Map<string, IssueSession>()
    for (const s of (fetched?.factory === owner && fetched?.linked_sessions) || []) {
      if (s.kind === "chat") byId.set(s.id, s)
    }
    if (existingChat) byId.set(existingChat.id, existingChat)
    return sortIssueSessions([...byId.values()])[0]
  }, [existingChat, fetched, owner])
  const effectiveFactory = summary?.factory ?? fetched?.factory ?? factory
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState<"start" | "spec" | null>(null)
  const [repo, number] = id.split("#")
  const githubUrl = `https://github.com/${repo}/issues/${number}`
  const act = async (kind: "start" | "spec", fn: () => Promise<void>) => {
    setError(null)
    setBusy(kind)
    try {
      await fn()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(null)
    }
  }
  const cancel = async () => {
    setError(null)
    try {
      await post(under(path, "cancel"), {})
    } catch (e) {
      setError((e as Error).message)
    }
  }
  // A web link opens in a tab made during the click, so the browser lets it through after the server answers.
  const openInT3 = async () => {
    setError(null)
    const tab = backend?.open_mode === "desktop" ? null : window.open("about:blank", "_blank")
    if (tab) tab.opener = null
    try {
      const found = await post<{ url: string }>(`${threadPath(id)}/t3`, effectiveFactory ? { factory: effectiveFactory } : {})
      openT3(found.url, tab)
    } catch (e) {
      tab?.close()
      setError((e as Error).message)
    }
  }
  const hasRun = timeline.items.length > 0 || timeline.running || (timeline.connected && timeline.status !== "new")
  const unstarted = timeline.connected && !timeline.notFound && !hasRun
  return (
    <>
      <header className="flex h-16 shrink-0 items-center gap-2 border-b px-4">
        <SidebarTrigger className="-ml-1" />
        <Separator orientation="vertical" className="mr-2 data-vertical:h-4 data-vertical:self-center" />
        <Breadcrumb className="min-w-0">
          <BreadcrumbList>
            <BreadcrumbItem className="hidden md:block">{repo}</BreadcrumbItem>
            <BreadcrumbSeparator className="hidden md:block" />
            <BreadcrumbItem>
              <BreadcrumbPage>#{number}</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        {!timeline.notFound && timeline.connected && (
          <span data-testid="status" className="flex items-center gap-1 text-sm text-muted-foreground [&_svg]:size-4">
            <StatusIcon status={timeline.status as ThreadSummary["status"]} />
            {unstarted ? "no run yet" : timeline.status === "stale" ? "stopped" : timeline.status}
          </span>
        )}
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {timeline.connected && !timeline.notFound && linkedChat && (
            <Button
              variant="outline"
              size="sm"
              data-testid="switch-session"
              aria-label="Open live session"
              title={linkedChat.title}
              onClick={() => onOpen(linkedChat.id)}
            >
              <MessageSquareIcon /> <span className="hidden sm:inline">Live session</span>
            </Button>
          )}
          {timeline.connected && !timeline.notFound && backend?.backend === "t3" && (
            <Button variant="outline" size="sm" data-testid="open-in-t3" aria-label="Open in T3 Code" onClick={openInT3}>
              <ExternalLinkIcon /> <span className="hidden sm:inline">Open in T3 Code</span>
            </Button>
          )}
          {timeline.running && (
            <Button variant="outline" size="sm" onClick={cancel}>
              <SquareIcon /> Cancel
            </Button>
          )}
        </div>
        {error && !unstarted && <span role="alert" className="text-sm text-destructive">{error}</span>}
      </header>
      {timeline.notFound ? (
        <SessionNotFound kind="thread" id={id} onOpen={onOpen} />
      ) : unstarted ? (
        <div className="flex min-h-0 flex-1 items-center justify-center p-4 md:p-6">
          <Empty className="max-w-lg flex-none border p-8" data-testid="empty-issue">
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <CircleDotIcon />
              </EmptyMedia>
              <EmptyTitle>No conductor run for {id} yet</EmptyTitle>
              <EmptyDescription>
                Start a conductor run on this issue{onSpec && ", or open a live session to write or refine its spec"}.
              </EmptyDescription>
            </EmptyHeader>
            <EmptyContent className="max-w-lg">
              <div className="flex flex-wrap justify-center gap-2">
                <Button size="sm" disabled={busy !== null} onClick={() => act("start", () => onStart(id, effectiveFactory ?? undefined))}>
                  <PlayIcon /> {busy === "start" ? "Starting…" : "Start run"}
                </Button>
                {onSpec && (
                  <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => act("spec", () => onSpec(id, effectiveFactory ?? undefined))}>
                    <MessageSquareIcon /> {busy === "spec" ? "Opening…" : "Spec in session"}
                  </Button>
                )}
                {existingChat && (
                  <Button size="sm" variant="outline" title={existingChat.title} onClick={() => onOpen(existingChat.id)}>
                    <MessageSquareIcon /> Open existing session
                  </Button>
                )}
                <Button size="sm" variant="outline" asChild>
                  <a href={githubUrl} target="_blank" rel="noreferrer">
                    <ExternalLinkIcon /> Open on GitHub
                  </a>
                </Button>
              </div>
              {error && (
                <p role="alert" className="text-sm text-destructive">
                  {error}
                </p>
              )}
            </EmptyContent>
          </Empty>
        </div>
      ) : !timeline.connected ? (
        <div className="flex min-h-0 flex-1 items-center justify-center p-6 text-sm text-muted-foreground">
          Loading {id}…
        </div>
      ) : (
        <Chat scope={{ thread: path }} timeline={timeline} empty={`No conductor runs for ${id} yet.`}>
          <Composer path={path} timeline={timeline} />
        </Chat>
      )}
    </>
  )
}

// All the page shows while the server answers 503 hq_web_stopped. `reason` is the server's fixed wording, with no path
// or file content in it.
function Stopped({ reason }: { reason: string }) {
  return (
    <main className="flex min-h-svh items-center justify-center p-4 md:p-6">
      <Empty className="max-w-lg flex-none border p-6 md:p-10" role="alert" data-testid="stopped">
        <EmptyHeader className="max-w-md">
          <EmptyMedia variant="icon">
            <CircleAlertIcon />
          </EmptyMedia>
          <EmptyTitle className="text-base">hq web has stopped</EmptyTitle>
          <EmptyDescription>It can't read something it depends on, so it shows no work until that is fixed.</EmptyDescription>
        </EmptyHeader>
        <EmptyContent className="max-w-md gap-4">
          <p data-testid="stopped-reason" className="w-full rounded-lg bg-muted px-4 py-3 font-medium wrap-break-word">
            {reason}
          </p>
          <p className="text-muted-foreground">
            The terminal that runs hq web names the file. Fix it on that computer, and this page comes back by itself. Runs
            that already started keep going.
          </p>
        </EmptyContent>
      </Empty>
    </main>
  )
}

const NOTHING: State = { factories: [], repos: [], threads: [], chats: [] }

export default function App() {
  const [state, setState] = React.useState<State>(NOTHING)
  const [stopped, setStopped] = React.useState<string | null>(null)
  const [selected, setSelected] = React.useState<string | null>(fromHash)
  const select = React.useCallback((id: string) => {
    window.location.hash = toHash(id)
    setSelected(id)
  }, [])
  const prevWaiting = React.useRef<Set<string> | null>(null)
  const stateEtag = React.useRef<string | null>(null)
  const loadSeq = React.useRef(0)
  const load = React.useCallback(() => {
    const seq = ++loadSeq.current
    const headers: Record<string, string> = {}
    if (stateEtag.current) headers["If-None-Match"] = stateEtag.current
    fetch("/api/state", { cache: "no-store", headers })
      .then(async (res) => {
        if (seq !== loadSeq.current) return
        if (res.status === 304) return
        if (!res.ok) {
          const error = (await res.json()) as { code?: string; error?: string }
          if (seq !== loadSeq.current || error.code !== "hq_web_stopped") return
          stateEtag.current = null
          prevWaiting.current = null
          closeNotifications()
          setState(NOTHING)
          setStopped(error.error ?? "")
          return
        }
        const etag = res.headers.get("ETag")
        const next = (await res.json()) as State
        if (seq !== loadSeq.current) return
        if (etag) stateEtag.current = etag
        const waiting = [
          ...waitingThreads(next).map((t) => ({ id: t.id, title: `${t.id} needs you`, body: stopHeadline(t.question) })),
          ...waitingChats(next).map((c) => ({ id: c.id, title: `${c.title} needs you`, body: c.question || "Waiting for your answer" })),
        ]
        const ids = new Set(waiting.map((w) => w.id))
        const prev = prevWaiting.current
        prevWaiting.current = ids
        if (prev !== null) {
          for (const item of waiting) {
            if (!prev.has(item.id)) notifyWaitingSession(item, select)
          }
        }
        setState(next)
        setStopped(null)
      })
      .catch(() => {})
  }, [select])
  React.useEffect(() => {
    load()
    const timer = setInterval(load, 2000)
    const onHash = () => setSelected(fromHash())
    window.addEventListener("hashchange", onHash)
    return () => {
      clearInterval(timer)
      window.removeEventListener("hashchange", onHash)
    }
  }, [load])
  // Unmounting Pages drops every view, event stream and answer it held, so a repair starts from fresh reads.
  if (stopped !== null) return <Stopped reason={stopped} />
  return <Pages state={state} setState={setState} load={load} selected={selected} select={select} />
}

function Pages({
  state,
  setState,
  load,
  selected,
  select,
}: {
  state: State
  setState: React.Dispatch<React.SetStateAction<State>>
  load: () => void
  selected: string | null
  select: (id: string) => void
}) {
  const [permissions, setPermissions] = React.useState<PermissionMode | null>(null)
  const effectivePermissions: PermissionMode = permissions ?? state.default_permissions ?? "auto"
  // A new default from Settings replaces Home's own pick, so the next session and Spec in session use it.
  React.useEffect(() => setPermissions(null), [state.default_permissions])

  const mineInbox = useJSON<InboxData>("/api/inbox", { reloadOnFocus: true })
  const inboxCount = mineInboxCount(state, mineInbox.data)
  React.useEffect(() => {
    document.title = inboxCount > 0 ? `(${inboxCount}) hq web` : "hq web"
    return () => {
      document.title = "hq web"
    }
  }, [inboxCount])
  const start = React.useCallback(
    async (target: string, factory?: string) => {
      const t = await post("/api/threads", { target, factory })
      setState((s) => ({ ...s, threads: s.threads.some((x) => x.id === t.id) ? s.threads.map((x) => (x.id === t.id ? t : x)) : [...s.threads, t] }))
      select(t.id)
    },
    [select, setState],
  )
  const startIn = React.useCallback(
    async (target: string, factory?: string) => {
      try {
        await start(target, factory)
      } catch (e) {
        // A run already going is the run to watch, using the canonical owner/repo#N id from the 409 body.
        if (!(e instanceof ApiError) || e.status !== 409 || typeof e.data.id !== "string" || !/already running/.test(e.message)) {
          throw e
        }
        select(e.data.id)
      }
    },
    [start, select],
  )
  const opened = React.useCallback(
    (c: ChatSummary) => {
      setState((s) => ({ ...s, chats: [...s.chats.filter((x) => x.id !== c.id), c] }))
      select(c.id)
    },
    [select, setState],
  )
  // A close the server refuses opens the session, which says why.
  const [closeError, setCloseError] = React.useState<{ id: string; message: string } | null>(null)
  const close = React.useCallback(
    (id: string) => {
      closeChat(id).then(load, (e: Error) => {
        setCloseError({ id, message: e.message })
        select(id)
      })
    },
    [load, select],
  )
  const specChat = React.useCallback(
    async (target: string, factory?: string) =>
      opened(await post<ChatSummary>("/api/chats", { issue: target, factory, permissions: effectivePermissions })),
    [opened, effectivePermissions],
  )
  const actions = React.useMemo(() => ({ specChat }), [specChat])
  const onSpec = state.chat_backend?.backend === "off" ? undefined : specChat
  const queueActions = React.useMemo(() => ({ onOpen: select, onStart: startIn, onSpec }), [select, startIn, onSpec])
  const chat = selected && selected.startsWith("chat_") ? state.chats.find((c) => c.id === selected) : undefined
  const [, viewFactory, viewName] = selected?.startsWith("f:") ? selected.split(":") : []
  const factory = state.factories.find((f) => f.id === viewFactory)
  const selectedIssue = selected && selected.includes("#") ? selected : null
  const selectedThread = selectedIssue ? state.threads.find((t) => t.id === selectedIssue) : undefined
  const linkedChatRun = chat?.issue ? state.threads.find((t) => t.id === chat.issue && t.factory === chat.factory) : undefined
  const issueFactory = selectedIssue
    ? (selectedThread?.factory ??
        state.factories.find((f) => f.repos.includes(selectedIssue.split("#")[0]))?.id)
    : undefined
  const issueTitles = React.useMemo(() => {
    const map: Record<string, string> = {}
    for (const item of mineInbox.data?.items ?? []) {
      if (item.kind === "issue" && item.title) map[`${item.repo}#${item.number}`] = item.title
    }
    if (state.issue_titles) Object.assign(map, state.issue_titles)
    return map
  }, [mineInbox.data?.items, state.issue_titles])

  return (
    <TooltipProvider>
      <CardActions.Provider value={actions}>
      <SidebarProvider>
        <AppSidebar
          threads={state.threads}
          chats={state.chats}
          factories={state.factories}
          issueTitles={issueTitles}
          inboxCount={inboxCount}
          selected={selected}
          onOpen={select}
          onClose={close}
        />
        <SidebarInset className="h-svh overflow-hidden">
          {!selected || selected === "new" ? (
            <Home
              state={state}
              inbox={mineInbox}
              backend={state.chat_backend}
              permissions={effectivePermissions}
              onPermissionsChange={setPermissions}
              onCreated={opened}
              onOpen={select}
            />
          ) : selected?.startsWith("chat_") ? (
            <LiveChat
              key={selected}
              id={selected}
              summary={chat}
              factory={state.factories.find((f) => f.id === chat?.factory)}
              factories={state.factories}
              threads={state.threads}
              backend={state.chat_backend}
              linkedRun={linkedChatRun}
              onStatus={load}
              onOpen={select}
              onPermissionsChange={setPermissions}
              closeError={closeError?.id === selected ? closeError.message : null}
            />
          ) : selected === "activity" ? (
            <Activity state={state} onOpen={select} />
          ) : selected === "settings" ? (
            <GlobalSettings />
          ) : selected?.startsWith("f:") ? (
            factory && VIEWS.includes(viewName as ViewName) ? (
              <FactoryView key={selected} factory={factory} view={viewName as ViewName} state={state} inbox={mineInbox} actions={queueActions} />
            ) : (
              <div className="p-6 text-sm text-muted-foreground">Loading the factory…</div>
            )
          ) : selected !== "inbox" ? (
            <Thread
              key={selected}
              id={selected}
              summary={selectedThread}
              factory={issueFactory}
              backend={state.chat_backend}
              chats={state.chats.filter((c) => c.issue === selected)}
              onStatus={load}
              onStart={startIn}
              onSpec={onSpec}
              onOpen={select}
            />
          ) : (
            <Inbox state={state} mineInbox={mineInbox} actions={queueActions} onStatus={load} />
          )}
        </SidebarInset>
      </SidebarProvider>
      </CardActions.Provider>
    </TooltipProvider>
  )
}
