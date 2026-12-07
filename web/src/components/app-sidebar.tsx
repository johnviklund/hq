import * as React from "react"

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupAction,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarRail,
} from "@/components/ui/sidebar"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useTheme, type Theme } from "@/lib/theme"
import { VIEW_LABELS, VIEWS, type ChatSummary, type Factory, type IssueSession, type ThreadSummary, type ViewName } from "@/lib/api"
import { chatToSession, parseTs, sortIssueSessions, threadToSession } from "@/lib/sessions"
import {
  ActivityIcon,
  ChevronRightIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  CircleDotIcon,
  CircleSlashIcon,
  FactoryIcon,
  HouseIcon,
  InboxIcon,
  LoaderIcon,
  MessageSquareIcon,
  MonitorIcon,
  MoonIcon,
  SettingsIcon,
  SquarePenIcon,
  SunIcon,
  XIcon,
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
    case "closed":
      return <CircleCheckIcon className="text-muted-foreground" />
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
  issueTitles?: Record<string, string>
  inboxCount: number
  selected: string | null
  onOpen: (id: string) => void
  /** Close an open session that is not answering. */
  onClose: (id: string) => void
}

const NAV = [
  { id: "new", label: "Home", icon: HouseIcon },
  { id: "inbox", label: "Inbox", icon: InboxIcon },
  { id: "activity", label: "Activity", icon: ActivityIcon },
]

// Waiting for your answer first, then running, then open sessions with a conductor.
const RANK: Record<string, number> = { waiting: 0, running: 1, new: 1 }

type ActiveRow = {
  key: string
  id: string
  sessionIds: string[]
  title: string
  subtitle: string | null
  status: ThreadSummary["status"] | ChatSummary["status"]
  factory: string | null
  canClose: boolean
  updatedAt: string | null
}

export function AppSidebar({ threads, chats, factories, issueTitles, inboxCount, selected, onOpen, onClose, ...props }: Props) {
  // Home is the new session: open it and put the cursor in its composer.
  const newSession = () => {
    onOpen("new")
    requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>("textarea[aria-label='Your message']")?.focus())
  }
  const name = (id: string | null) => factories.find((f) => f.id === id)?.name ?? id ?? ""
  // Active sessions: collapse active runs and open linked chats for the same owner/repo#N into one row using
  // the same click priority (waiting > running with run over chat > newest). Unlinked chats stay separate, and
  // Close stays available when an idle chat is the issue's sole active session.
  const byIssue = new Map<string, { factory: string | null; sessions: IssueSession[] }>()
  const unlinked: ActiveRow[] = []
  for (const t of threads) {
    if (!t.active && t.status !== "waiting") continue
    const group = byIssue.get(t.id) ?? { factory: t.factory, sessions: [] }
    if (!group.factory && t.factory) group.factory = t.factory
    group.sessions.push(threadToSession(t))
    byIssue.set(t.id, group)
  }
  for (const c of chats) {
    if (c.status === "cancelled" || c.status === "failed" || c.status === "closed") continue
    if (c.issue) {
      const group = byIssue.get(c.issue) ?? { factory: c.factory, sessions: [] }
      if (!group.factory && c.factory) group.factory = c.factory
      group.sessions.push(chatToSession(c))
      byIssue.set(c.issue, group)
    } else {
      unlinked.push({
        key: c.id,
        id: c.id,
        sessionIds: [c.id],
        title: c.title,
        subtitle: null,
        status: c.status,
        factory: c.factory as string | null,
        canClose: c.status === "idle",
        updatedAt: c.updated_at ?? null,
      })
    }
  }
  const active: ActiveRow[] = [...unlinked]
  for (const [issueKey, group] of byIssue.entries()) {
    const ordered = sortIssueSessions(group.sessions)
    const primary = ordered[0]
    const knownTitle = issueTitles?.[issueKey]
    const title = knownTitle || (ordered.length === 1 && primary.kind === "chat" ? primary.title : issueKey)
    const subtitle = title !== issueKey ? issueKey : null
    const newestAt = ordered.reduce<string | null>(
      (best, s) => (parseTs(s.updated_at) > parseTs(best) ? (s.updated_at ?? null) : best),
      null,
    )
    active.push({
      key: issueKey,
      id: primary.id,
      sessionIds: ordered.map((s) => s.id),
      title,
      subtitle,
      status: primary.status,
      factory: group.factory,
      canClose: ordered.length === 1 && primary.kind === "chat" && primary.status === "idle",
      updatedAt: newestAt,
    })
  }
  active.sort((a, b) => {
    const rankDiff = (RANK[a.status] ?? 2) - (RANK[b.status] ?? 2)
    if (rankDiff !== 0) return rankDiff
    const tsDiff = parseTs(b.updatedAt) - parseTs(a.updatedAt)
    if (tsDiff !== 0) return tsDiff
    return a.key.localeCompare(b.key)
  })
  const many = factories.length > 1

  return (
    <Sidebar collapsible="icon" {...props}>
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" tooltip="hq web" onClick={() => onOpen("new")} data-testid="brand">
              <div className="flex aspect-square size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
                <FactoryIcon className="size-4" />
              </div>
              <div className="grid flex-1 text-left text-sm leading-tight">
                <span className="truncate font-semibold">hq web</span>
                <span className="truncate text-xs text-muted-foreground">
                  {factories.length} {factories.length === 1 ? "factory" : "factories"}
                </span>
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarMenu>
            {NAV.map(({ id, label, icon: Icon }) => (
              <SidebarMenuItem key={id}>
                <SidebarMenuButton tooltip={label} isActive={selected === id} onClick={() => onOpen(id)} data-testid={`nav-${id}`}>
                  <Icon />
                  <span>{label}</span>
                </SidebarMenuButton>
                {id === "inbox" && inboxCount > 0 && (
                  <SidebarMenuBadge
                    data-testid="inbox-count"
                    aria-label={`${inboxCount} waiting on you`}
                    className="bg-amber-500/15 text-amber-700 peer-hover/menu-button:text-amber-700 peer-data-active/menu-button:text-amber-700 dark:text-amber-400 dark:peer-hover/menu-button:text-amber-400"
                  >
                    {inboxCount}
                  </SidebarMenuBadge>
                )}
                {id === "inbox" && inboxCount > 0 && (
                  <span aria-hidden className="pointer-events-none absolute top-1.5 left-5.5 hidden size-2 rounded-full bg-amber-500 ring-2 ring-sidebar group-data-[collapsible=icon]:block" />
                )}
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
        <SidebarGroup>
          <SidebarGroupLabel>Active sessions</SidebarGroupLabel>
          <SidebarGroupAction title="New session" aria-label="New session" data-testid="new-session" onClick={newSession}>
            <SquarePenIcon />
          </SidebarGroupAction>
          <SidebarMenu data-testid="active-sessions">
            {active.length === 0 && (
              <p className="px-2 py-1 text-xs text-muted-foreground group-data-[collapsible=icon]:hidden">No active sessions</p>
            )}
            {active.map((x) => (
              <SidebarMenuItem key={x.key}>
                <SidebarMenuButton
                  tooltip={[x.title, x.subtitle, many && name(x.factory), x.status].filter(Boolean).join(" · ")}
                  isActive={!!selected && x.sessionIds.includes(selected)}
                  className={x.subtitle ? "h-auto items-start py-1.5" : undefined}
                  onClick={() => onOpen(x.id)}
                >
                  <StatusIcon status={x.status} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate">{x.title}</div>
                    {x.subtitle && <div className="truncate text-[11px] leading-tight text-muted-foreground">{x.subtitle}</div>}
                  </div>
                  {many && <span className="shrink-0 text-xs text-muted-foreground">{name(x.factory)}</span>}
                </SidebarMenuButton>
                {x.canClose && (
                  <SidebarMenuAction showOnHover title="Close session" aria-label={`Close ${x.title}`} data-testid="close-session" onClick={() => onClose(x.id)}>
                    <XIcon />
                  </SidebarMenuAction>
                )}
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
        <SidebarGroup>
          <SidebarGroupLabel>Factories</SidebarGroupLabel>
          <SidebarMenu data-testid="factories">
            {factories.map((f) => (
              <FactoryItem key={f.id} factory={f} selected={selected} onOpen={onOpen} />
            ))}
          </SidebarMenu>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter>
        <SidebarMenu>
          <ThemeItem />
          <SidebarMenuItem>
            <SidebarMenuButton tooltip="Settings" isActive={selected === "settings"} onClick={() => onOpen("settings")} data-testid="nav-settings">
              <SettingsIcon />
              <span>Settings</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}

const THEMES: { value: Theme; label: string; icon: typeof SunIcon }[] = [
  { value: "light", label: "Light", icon: SunIcon },
  { value: "dark", label: "Dark", icon: MoonIcon },
  { value: "system", label: "System", icon: MonitorIcon },
]

/** Light, dark or the OS setting, picked from the sidebar footer; the choice stays in this browser. */
function ThemeItem() {
  const [theme, setTheme] = useTheme()
  const current = THEMES.find((t) => t.value === theme) ?? THEMES[2]
  const Icon = current.icon
  return (
    <SidebarMenuItem>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <SidebarMenuButton tooltip={`Theme: ${current.label}`} data-testid="theme">
            <Icon />
            <span>Theme</span>
            <span className="ml-auto text-xs text-muted-foreground">{current.label}</span>
          </SidebarMenuButton>
        </DropdownMenuTrigger>
        <DropdownMenuContent side="right" align="end" className="w-40">
          <DropdownMenuLabel className="text-xs text-muted-foreground">Theme</DropdownMenuLabel>
          <DropdownMenuRadioGroup value={theme} onValueChange={(v) => setTheme(v as Theme)}>
            {THEMES.map(({ value, label, icon: ItemIcon }) => (
              <DropdownMenuRadioItem key={value} value={value} data-testid={`theme-${value}`}>
                <ItemIcon className="text-muted-foreground" />
                {label}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
    </SidebarMenuItem>
  )
}

/** A factory and its views. It opens by itself when one of its views is picked, and the user can fold it again. */
function FactoryItem({ factory, selected, onOpen }: { factory: Factory; selected: string | null; onOpen: (id: string) => void }) {
  const inside = !!selected?.startsWith(`f:${factory.id}:`)
  const [open, setOpen] = React.useState(inside)
  React.useEffect(() => {
    if (inside) setOpen(true)
  }, [inside, selected])
  return (
    <Collapsible asChild open={open} onOpenChange={setOpen} className="group/collapsible">
      <SidebarMenuItem data-testid={`factory-${factory.id}`}>
        <CollapsibleTrigger asChild>
          <SidebarMenuButton tooltip={factory.name}>
            <FactoryIcon />
            <span className="min-w-0 flex-1 truncate">{factory.name}</span>
            <ChevronRightIcon className="ml-auto text-muted-foreground transition-transform duration-200 group-data-[state=open]/collapsible:rotate-90" />
          </SidebarMenuButton>
        </CollapsibleTrigger>
        <CollapsibleContent>
          <SidebarMenuSub>
            {VIEWS.map((v) => (
              <SidebarMenuSubItem key={v}>
                <SidebarMenuSubButton asChild isActive={selected === viewId(factory.id, v)}>
                  <button type="button" onClick={() => onOpen(viewId(factory.id, v))}>
                    <span>{VIEW_LABELS[v]}</span>
                  </button>
                </SidebarMenuSubButton>
              </SidebarMenuSubItem>
            ))}
          </SidebarMenuSub>
        </CollapsibleContent>
      </SidebarMenuItem>
    </Collapsible>
  )
}
