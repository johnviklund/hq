import * as React from "react"

import { CardActions } from "@/components/a2ui-card"
import { AppSidebar, StatusIcon } from "@/components/app-sidebar"
import { Chat, Composer, useTimeline } from "@/components/chat"
import { LiveChat } from "@/components/live-chat"
import { FactoryView } from "@/components/views/factory"
import { Activity } from "@/components/views/activity"
import { GlobalSettings } from "@/components/views/global"
import { Inbox } from "@/components/views/inbox"
import { Home } from "@/components/views/home"
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar"
import { TooltipProvider } from "@/components/ui/tooltip"
import { closeChat, getJSON, mineInboxCount, openT3, post, stopHeadline, threadPath, VIEWS, waitingChats, waitingThreads, type ChatBackend, type ChatSummary, type Inbox as InboxData, type PermissionMode, type State, type ThreadSummary, type ViewName } from "@/lib/api"
import { notifyWaitingSession } from "@/lib/notifications"
import { useJSON } from "@/components/views/page"
import { ExternalLinkIcon, SquareIcon } from "lucide-react"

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

function Thread({ id, factory, backend, onStatus }: { id: string; factory?: string | null; backend?: ChatBackend; onStatus: () => void }) {
  const timeline = useTimeline(threadPath(id))
  // The sidebar polls every 2 s; a status change here refreshes it at once.
  React.useEffect(() => {
    onStatus()
  }, [timeline.status, onStatus])
  const [error, setError] = React.useState<string | null>(null)
  const [repo, number] = id.split("#")
  const cancel = async () => {
    setError(null)
    try {
      await post(`${threadPath(id)}/cancel`, {})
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
      const found = await post<{ url: string }>(`${threadPath(id)}/t3`, factory ? { factory } : {})
      openT3(found.url, tab)
    } catch (e) {
      tab?.close()
      setError((e as Error).message)
    }
  }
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
        <span data-testid="status" className="flex items-center gap-1 text-sm text-muted-foreground [&_svg]:size-4">
          <StatusIcon status={timeline.status as ThreadSummary["status"]} />
          {timeline.status === "stale" ? "stopped" : timeline.status}
        </span>
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {backend?.backend === "t3" && (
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
        {error && <span role="alert" className="text-sm text-destructive">{error}</span>}
      </header>
      <Chat scope={{ thread: id }} timeline={timeline} empty={`No conductor runs for ${id} yet.`}>
        <Composer id={id} timeline={timeline} />
      </Chat>
    </>
  )
}

export default function App() {
  const [state, setState] = React.useState<State>({ factories: [], repos: [], threads: [], chats: [] })
  const [selected, setSelected] = React.useState<string | null>(fromHash)
  const [permissions, setPermissions] = React.useState<PermissionMode | null>(null)
  const effectivePermissions: PermissionMode = permissions ?? state.default_permissions ?? "auto"
  // A new default from Settings replaces Home's own pick, so the next session and Spec in session use it.
  React.useEffect(() => setPermissions(null), [state.default_permissions])

  const select = React.useCallback((id: string) => {
    window.location.hash = toHash(id)
    setSelected(id)
  }, [])
  const prevWaiting = React.useRef<Set<string> | null>(null)
  const load = React.useCallback(() => {
    getJSON<State>("/api/state")
      .then((next) => {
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
      })
      .catch(() => {})
  }, [select])
  const mineInbox = useJSON<InboxData>("/api/inbox", { reloadOnFocus: true })
  const inboxCount = mineInboxCount(state, mineInbox.data)
  React.useEffect(() => {
    document.title = inboxCount > 0 ? `(${inboxCount}) hq web` : "hq web"
  }, [inboxCount])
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
  const start = React.useCallback(
    async (target: string, factory?: string) => {
      const t = await post("/api/threads", { target, factory })
      setState((s) => ({ ...s, threads: s.threads.some((x) => x.id === t.id) ? s.threads.map((x) => (x.id === t.id ? t : x)) : [...s.threads, t] }))
      select(t.id)
    },
    [select],
  )
  const startIn = React.useCallback(
    async (target: string, factory?: string) => {
      try {
        await start(target, factory)
      } catch (e) {
        // A run already going is the run to watch.
        if (!/already running/.test((e as Error).message)) throw e
        select(target)
      }
    },
    [start, select],
  )
  const opened = React.useCallback(
    (c: ChatSummary) => {
      setState((s) => ({ ...s, chats: [...s.chats.filter((x) => x.id !== c.id), c] }))
      select(c.id)
    },
    [select],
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
  const queueActions = React.useMemo(() => ({ onOpen: select, onStart: startIn, onSpec: specChat }), [select, startIn, specChat])
  const chat = selected && selected.startsWith("chat_") ? state.chats.find((c) => c.id === selected) : undefined
  const [, viewFactory, viewName] = selected?.startsWith("f:") ? selected.split(":") : []
  const factory = state.factories.find((f) => f.id === viewFactory)

  return (
    <TooltipProvider>
      <CardActions.Provider value={actions}>
      <SidebarProvider>
        <AppSidebar
          threads={state.threads}
          chats={state.chats}
          factories={state.factories}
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
              backend={state.chat_backend}
              onStatus={load}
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
              factory={state.threads.find((t) => t.id === selected)?.factory}
              backend={state.chat_backend}
              onStatus={load}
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
