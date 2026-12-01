import * as React from "react"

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
import { VIEW_LABELS, VIEWS, type ChatSummary, type Factory, type ThreadSummary, type ViewName } from "@/lib/api"
import {
  ActivityIcon,
  ChevronRightIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  CircleDotIcon,
  CircleSlashIcon,
  FactoryIcon,
  InboxIcon,
  LoaderIcon,
  MessageSquareIcon,
  PlayIcon,
  SettingsIcon,
  SquarePenIcon,
} from "lucide-react"

/** The selection of a factory's view, as App keeps it: `f:<factory>:<view>`. */
export const viewId = (factory: string, view: ViewName) => `f:${factory}:${view}`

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
  threads: ThreadSummary[]
  chats: ChatSummary[]
  factories: Factory[]
  selected: string | null
  onOpen: (id: string) => void
  onStart: (target: string) => Promise<void>
}

const GLOBAL = [
  { id: "new", label: "New chat", icon: SquarePenIcon },
  { id: "inbox", label: "Inbox", icon: InboxIcon },
  { id: "activity", label: "Activity", icon: ActivityIcon },
  { id: "settings", label: "Settings", icon: SettingsIcon },
]

export function AppSidebar({ threads, chats, factories, selected, onOpen, onStart, ...props }: Props) {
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
  const name = (id: string | null) => factories.find((f) => f.id === id)?.name ?? id ?? ""
  // Active sessions: runs going or waiting for an answer, and live chats still open.
  const active = [
    ...threads
      .filter((t) => t.active || t.status === "waiting")
      .map((t) => ({ id: t.id, title: t.id, status: t.status, factory: t.factory })),
    ...chats
      .filter((c) => c.status !== "cancelled" && c.status !== "failed")
      .map((c) => ({ id: c.id, title: c.title, status: c.status, factory: c.factory as string | null })),
  ]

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
                <span className="truncate text-xs">
                  {factories.length} {factories.length === 1 ? "factory" : "factories"}
                </span>
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
          {GLOBAL.map(({ id, label, icon: Icon }) => (
            <SidebarMenuItem key={id}>
              <SidebarMenuButton tooltip={label} isActive={selected === id} onClick={() => onOpen(id)} data-testid={`nav-${id}`}>
                <Icon />
                <span>{label}</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          ))}
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>Active sessions</SidebarGroupLabel>
          <SidebarMenu data-testid="active-sessions">
            {active.length === 0 && (
              <p className="px-2 text-xs text-muted-foreground group-data-[collapsible=icon]:hidden">Nothing running or waiting</p>
            )}
            {active.map((x) => (
              <SidebarMenuItem key={x.id}>
                <SidebarMenuButton tooltip={`${x.title} · ${name(x.factory)} · ${x.status}`} isActive={x.id === selected} onClick={() => onOpen(x.id)}>
                  <StatusIcon status={x.status} />
                  <span>{x.title}</span>
                </SidebarMenuButton>
                {factories.length > 1 && <SidebarMenuBadge>{name(x.factory)}</SidebarMenuBadge>}
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
        <SidebarGroup>
          <SidebarGroupLabel>Factories</SidebarGroupLabel>
          <SidebarMenu data-testid="factories">
            {factories.map((f) => (
              <Collapsible key={f.id} asChild defaultOpen={selected?.startsWith(`f:${f.id}:`)} className="group/collapsible">
                <SidebarMenuItem data-testid={`factory-${f.id}`}>
                  <CollapsibleTrigger asChild>
                    <SidebarMenuButton tooltip={f.name}>
                      <FactoryIcon />
                      <span>{f.name}</span>
                      <ChevronRightIcon className="ml-auto transition-transform duration-200 group-data-[state=open]/collapsible:rotate-90" />
                    </SidebarMenuButton>
                  </CollapsibleTrigger>
                  <CollapsibleContent>
                    <SidebarMenuSub>
                      {VIEWS.map((v) => (
                        <SidebarMenuSubItem key={v}>
                          <SidebarMenuSubButton asChild isActive={selected === viewId(f.id, v)}>
                            <button type="button" onClick={() => onOpen(viewId(f.id, v))}>
                              <span>{VIEW_LABELS[v]}</span>
                            </button>
                          </SidebarMenuSubButton>
                        </SidebarMenuSubItem>
                      ))}
                    </SidebarMenuSub>
                  </CollapsibleContent>
                </SidebarMenuItem>
              </Collapsible>
            ))}
          </SidebarMenu>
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
