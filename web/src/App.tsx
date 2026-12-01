import * as React from "react"

import { CardActions } from "@/components/a2ui-card"
import { AppSidebar, StatusIcon } from "@/components/app-sidebar"
import { Chat, Composer, useTimeline } from "@/components/chat"
import { LiveChat, NewChat } from "@/components/live-chat"
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar"
import { TooltipProvider } from "@/components/ui/tooltip"
import { getJSON, post, threadPath, type ChatSummary, type Issue, type PermissionMode, type State, type ThreadSummary } from "@/lib/api"
import { SquareIcon } from "lucide-react"

// The selection lives in the URL hash, so a reload opens it again: `#owner/repo/N` for an issue, `#chat/<id>` for a
// live chat and `#new` for a new chat. The selection itself is `owner/repo#N`, the chat's id, or "new".
const fromHash = () => {
  const h = window.location.hash
  if (h === "#new") return "new"
  const chat = h.match(/^#chat\/(chat_[0-9a-f]+)$/)
  if (chat) return chat[1]
  const m = h.match(/^#([\w.-]+\/[\w.-]+)\/(\d+)$/)
  return m ? `${m[1]}#${m[2]}` : null
}
const toHash = (id: string) => (id === "new" ? "new" : id.startsWith("chat_") ? `chat/${id}` : id.replace("#", "/"))

function Thread({ id, onStatus }: { id: string; onStatus: () => void }) {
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
  return (
    <>
      <header className="flex h-16 shrink-0 items-center gap-2 border-b px-4">
        <SidebarTrigger className="-ml-1" />
        <Separator orientation="vertical" className="mr-2 data-[orientation=vertical]:h-4" />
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
          {timeline.status}
        </span>
        {timeline.running && (
          <Button variant="outline" size="sm" className="ml-auto" onClick={cancel}>
            <SquareIcon /> Cancel
          </Button>
        )}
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
  const [issues, setIssues] = React.useState<{ items: Issue[]; errors: string[] }>({ items: [], errors: [] })
  const [selected, setSelected] = React.useState<string | null>(fromHash)
  const [permissions, setPermissions] = React.useState<PermissionMode | null>(null)
  const effectivePermissions: PermissionMode = permissions ?? state.default_permissions ?? "ask"

  const load = React.useCallback(() => {
    getJSON<typeof state>("/api/state").then(setState).catch(() => {})
  }, [])
  React.useEffect(() => {
    let live = true
    load()
    const timer = setInterval(load, 2000)
    getJSON<typeof issues>("/api/issues").then((i) => live && setIssues(i)).catch(() => {})
    const onHash = () => setSelected(fromHash())
    window.addEventListener("hashchange", onHash)
    return () => {
      live = false
      clearInterval(timer)
      window.removeEventListener("hashchange", onHash)
    }
  }, [load])

  const select = React.useCallback((id: string) => {
    window.location.hash = toHash(id)
    setSelected(id)
  }, [])
  const start = React.useCallback(
    async (target: string, factory?: string) => {
      const t = await post("/api/threads", { target, factory })
      setState((s) => ({ ...s, threads: s.threads.some((x) => x.id === t.id) ? s.threads.map((x) => (x.id === t.id ? t : x)) : [...s.threads, t] }))
      select(t.id)
    },
    [select],
  )
  const opened = React.useCallback(
    (c: ChatSummary) => {
      setState((s) => ({ ...s, chats: [...s.chats.filter((x) => x.id !== c.id), c] }))
      select(c.id)
    },
    [select],
  )
  const actions = React.useMemo(
    () => ({
      specChat: async (target: string) =>
        opened(await post<ChatSummary>("/api/chats", { issue: target, permissions: effectivePermissions })),
      startRun: async (target: string, factory: string) => {
        try {
          await start(target, factory)
        } catch (e) {
          // A run already going is the run to watch.
          if (!/already running/.test((e as Error).message)) throw e
          select(target)
        }
      },
    }),
    [opened, start, select, effectivePermissions],
  )
  const chat = selected && selected.startsWith("chat_") ? state.chats.find((c) => c.id === selected) : undefined

  return (
    <TooltipProvider>
      <CardActions.Provider value={actions}>
      <SidebarProvider>
        <AppSidebar
          repos={state.repos}
          threads={state.threads}
          chats={state.chats}
          factories={state.factories}
          issues={issues.items}
          issueErrors={issues.errors}
          selected={selected}
          onOpen={select}
          onStart={start}
          onNewChat={() => select("new")}
        />
        <SidebarInset className="h-svh overflow-hidden">
          {selected === "new" ? (
            <NewChat
              factories={state.factories}
              permissions={effectivePermissions}
              onPermissionsChange={setPermissions}
              onCreated={opened}
            />
          ) : selected?.startsWith("chat_") ? (
            <LiveChat
              key={selected}
              id={selected}
              summary={chat}
              factory={state.factories.find((f) => f.id === chat?.factory)}
              onStatus={load}
              onPermissionsChange={setPermissions}
            />
          ) : selected ? (
            <Thread key={selected} id={selected} onStatus={load} />
          ) : (
            <>
              <header className="flex h-16 shrink-0 items-center gap-2 border-b px-4">
                <SidebarTrigger className="-ml-1" />
              </header>
              <div className="flex flex-1 items-center justify-center p-6 text-center text-sm text-muted-foreground">
                Pick an issue in the sidebar, or enter repo#N, to start conductor. Pick a run to watch or answer it, or
                start a New chat with a factory's conductor.
              </div>
            </>
          )}
        </SidebarInset>
      </SidebarProvider>
      </CardActions.Provider>
    </TooltipProvider>
  )
}
