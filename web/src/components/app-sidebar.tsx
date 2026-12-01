import * as React from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarRail,
} from "@/components/ui/sidebar"
import type { ChatSummary, Factory, Issue, ThreadSummary } from "@/lib/api"
import {
  ChevronRightIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  CircleDotIcon,
  CircleSlashIcon,
  FactoryIcon,
  FolderGitIcon,
  LoaderIcon,
  MessageSquareIcon,
  PlayIcon,
  SquarePenIcon,
} from "lucide-react"

export function StatusIcon({ status }: { status: ThreadSummary["status"] | ChatSummary["status"] }) {
  switch (status) {
    case "idle":
      return <MessageSquareIcon />
    case "running":
      return <LoaderIcon className="animate-spin" />
    case "waiting":
      return <CircleAlertIcon className="text-amber-600" />
    case "finished":
      return <CircleCheckIcon className="text-emerald-600" />
    case "cancelled":
    case "failed":
    case "stale":
      return <CircleSlashIcon className="text-muted-foreground" />
    default:
      return <CircleDotIcon />
  }
}

type Props = React.ComponentProps<typeof Sidebar> & {
  repos: string[]
  threads: ThreadSummary[]
  chats: ChatSummary[]
  factories: Factory[]
  issues: Issue[]
  issueErrors: string[]
  selected: string | null
  onOpen: (id: string) => void
  onStart: (target: string) => Promise<void>
  onNewChat: () => void
}

export function AppSidebar({ repos, threads, chats, factories, issues, issueErrors, selected, onOpen, onStart, onNewChat, ...props }: Props) {
  const [target, setTarget] = React.useState("")
  const [error, setError] = React.useState<string | null>(null)
  const start = async (t: string) => {
    setError(null)
    try {
      await onStart(t)
      setTarget((now) => (now.trim() === t ? "" : now))
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const running = new Set(threads.filter((t) => t.active || t.status === "waiting").map((t) => t.id))

  return (
    <Sidebar collapsible="icon" {...props}>
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg">
              <div className="flex aspect-square size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
                <FactoryIcon className="size-4" />
              </div>
              <div className="grid flex-1 text-left text-sm leading-tight">
                <span className="truncate font-medium">hq web</span>
                <span className="truncate text-xs">conductor console</span>
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
          <SidebarMenuItem>
            <SidebarMenuButton tooltip="New chat" isActive={selected === "new"} onClick={onNewChat} data-testid="new-chat">
              <SquarePenIcon />
              <span>New chat</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        {chats.length > 0 && (
          <SidebarGroup>
            <SidebarGroupLabel>Chats</SidebarGroupLabel>
            <SidebarMenu data-testid="chats">
              {chats.map((c) => {
                const where = factories.find((f) => f.id === c.factory)?.name ?? c.factory
                return (
                  <SidebarMenuItem key={c.id}>
                    <SidebarMenuButton tooltip={`${c.title} · ${where} · ${c.status}`} isActive={c.id === selected} onClick={() => onOpen(c.id)}>
                      <StatusIcon status={c.status} />
                      <span>{c.title}</span>
                    </SidebarMenuButton>
                    {factories.length > 1 && <SidebarMenuBadge>{where}</SidebarMenuBadge>}
                  </SidebarMenuItem>
                )
              })}
            </SidebarMenu>
          </SidebarGroup>
        )}
        <SidebarGroup>
          <SidebarGroupLabel>Runs</SidebarGroupLabel>
          <SidebarMenu data-testid="runs">
            {threads.length === 0 && <p className="px-2 text-xs text-muted-foreground group-data-[collapsible=icon]:hidden">No runs yet</p>}
            {threads.map((t) => (
              <SidebarMenuItem key={t.id}>
                <SidebarMenuButton tooltip={`${t.id} · ${t.status}`} isActive={t.id === selected} onClick={() => onOpen(t.id)}>
                  <StatusIcon status={t.status} />
                  <span>{t.id}</span>
                </SidebarMenuButton>
                <SidebarMenuBadge>{t.status}</SidebarMenuBadge>
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
        <SidebarGroup>
          <SidebarGroupLabel>Issues</SidebarGroupLabel>
          <SidebarMenu>
            {repos.map((repo) => (
              <Collapsible key={repo} asChild defaultOpen className="group/collapsible">
                <SidebarMenuItem>
                  <CollapsibleTrigger asChild>
                    <SidebarMenuButton tooltip={repo}>
                      <FolderGitIcon />
                      <span>{repo}</span>
                      <ChevronRightIcon className="ml-auto transition-transform duration-200 group-data-[state=open]/collapsible:rotate-90" />
                    </SidebarMenuButton>
                  </CollapsibleTrigger>
                  <CollapsibleContent>
                    <SidebarMenuSub>
                      {issues
                        .filter((i) => i.repo === repo)
                        .map((i) => {
                          const id = `${i.repo}#${i.number}`
                          return (
                            <SidebarMenuSubItem key={id}>
                              <SidebarMenuSubButton
                                asChild
                                isActive={id === selected}
                                title={running.has(id) ? `Open ${id}` : `Start conductor for ${id}`}
                              >
                                <button type="button" onClick={() => (running.has(id) ? onOpen(id) : start(id))}>
                                  <span className="text-muted-foreground">#{i.number}</span>
                                  <span>{i.title}</span>
                                </button>
                              </SidebarMenuSubButton>
                            </SidebarMenuSubItem>
                          )
                        })}
                      {!issues.some((i) => i.repo === repo) && (
                        <p className="px-2 py-1 text-xs text-muted-foreground">No open issues listed</p>
                      )}
                    </SidebarMenuSub>
                  </CollapsibleContent>
                </SidebarMenuItem>
              </Collapsible>
            ))}
          </SidebarMenu>
          {issueErrors.length > 0 && (
            <p className="px-2 pt-2 text-xs text-muted-foreground group-data-[collapsible=icon]:hidden" title={issueErrors.join("\n")}>
              <Badge variant="outline">GitHub</Badge> {issueErrors.length} repo{issueErrors.length > 1 ? "s" : ""} not listed
            </p>
          )}
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter className="group-data-[collapsible=icon]:hidden">
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (target.trim()) start(target.trim())
          }}
        >
          <Input aria-label="Issue to run" placeholder="repo#N" value={target} onChange={(e) => setTarget(e.target.value)} />
          <Button type="submit" size="icon" aria-label="Start run" disabled={!target.trim()}>
            <PlayIcon />
          </Button>
        </form>
        {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
