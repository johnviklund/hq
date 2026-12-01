import * as React from "react"

import { AppSidebar, StatusIcon } from "@/components/app-sidebar"
import { Chat, useTimeline } from "@/components/chat"
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar"
import { TooltipProvider } from "@/components/ui/tooltip"
import { getJSON, post, threadPath, type Issue, type ThreadSummary } from "@/lib/api"
import { SquareIcon } from "lucide-react"

// The selected issue lives in the URL hash, `#owner/repo/N`, so a reload opens it again.
const fromHash = () => {
  const m = window.location.hash.match(/^#([\w.-]+\/[\w.-]+)\/(\d+)$/)
  return m ? `${m[1]}#${m[2]}` : null
}

function Thread({ id, onStatus }: { id: string; onStatus: () => void }) {
  const timeline = useTimeline(id)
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
      <Chat id={id} timeline={timeline} />
    </>
  )
}

export default function App() {
  const [state, setState] = React.useState<{ repos: string[]; threads: ThreadSummary[] }>({ repos: [], threads: [] })
  const [issues, setIssues] = React.useState<{ items: Issue[]; errors: string[] }>({ items: [], errors: [] })
  const [selected, setSelected] = React.useState<string | null>(fromHash)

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

  const select = (id: string) => {
    window.location.hash = id.replace("#", "/")
    setSelected(id)
  }
  const start = async (target: string) => {
    const t = await post("/api/threads", { target })
    setState((s) => ({ ...s, threads: s.threads.some((x) => x.id === t.id) ? s.threads.map((x) => (x.id === t.id ? t : x)) : [...s.threads, t] }))
    select(t.id)
  }

  return (
    <TooltipProvider>
      <SidebarProvider>
        <AppSidebar
          repos={state.repos}
          threads={state.threads}
          issues={issues.items}
          issueErrors={issues.errors}
          selected={selected}
          onOpen={select}
          onStart={start}
        />
        <SidebarInset className="h-svh overflow-hidden">
          {selected ? (
            <Thread key={selected} id={selected} onStatus={load} />
          ) : (
            <>
              <header className="flex h-16 shrink-0 items-center gap-2 border-b px-4">
                <SidebarTrigger className="-ml-1" />
              </header>
              <div className="flex flex-1 items-center justify-center p-6 text-center text-sm text-muted-foreground">
                Pick an issue in the sidebar, or enter repo#N, to start conductor. Pick a run to watch or answer it.
              </div>
            </>
          )}
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  )
}
