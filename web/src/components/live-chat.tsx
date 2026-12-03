// Live chats with a local factory's conductor: a new chat with its factory switcher, and an open chat.
import * as React from "react"

import { Chat, useTimeline } from "@/components/chat"
import { Badge } from "@/components/ui/badge"
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { SidebarTrigger } from "@/components/ui/sidebar"
import { Textarea } from "@/components/ui/textarea"
import { chatPath, formatBackend, formatSeat, openT3, post, type ChatBackend, type ChatSummary, type Factory, type PermissionMode } from "@/lib/api"
import { ArrowUpIcon, ExternalLinkIcon, LoaderIcon, ShieldCheckIcon, SquareIcon } from "lucide-react"

export const PERMISSION_LABELS: Record<PermissionMode, string> = {
  ask: "Ask each time",
  "auto-read": "Auto-allow reads",
  auto: "Auto-allow all",
}

export function PermissionSelect({
  value,
  onChange,
  disabled,
  compact,
  label = "Permissions",
  testId = "permission-select",
}: {
  value: PermissionMode
  onChange: (mode: PermissionMode) => void
  disabled?: boolean
  compact?: boolean
  label?: string
  testId?: string
}) {
  return (
    <Select value={value} onValueChange={(v) => onChange(v as PermissionMode)} disabled={disabled}>
      <SelectTrigger
        aria-label={label}
        data-testid={testId}
        className={compact ? "h-8 w-auto min-w-36 text-xs" : "min-w-44"}
      >
        <ShieldCheckIcon className="mr-1.5 size-3.5 shrink-0 text-muted-foreground" />
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {(Object.entries(PERMISSION_LABELS) as [PermissionMode, string][]).map(([mode, label]) => (
          <SelectItem key={mode} value={mode}>
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

function MessageComposer({ disabled, placeholder, onSend }: { disabled: boolean; placeholder: string; onSend: (text: string) => Promise<void> }) {
  const [text, setText] = React.useState("")
  const [error, setError] = React.useState<string | null>(null)
  const [sending, setSending] = React.useState(false)
  const send = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!text.trim() || disabled || sending) return
    setError(null)
    setSending(true)
    try {
      await onSend(text.trim())
      setText("")
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSending(false)
    }
  }
  return (
    <form onSubmit={send} className="mx-auto w-full max-w-3xl space-y-2 p-3 md:p-4" aria-label="Message">
      <div className="relative">
        <Textarea
          aria-label="Your message"
          placeholder={placeholder}
          disabled={disabled}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault()
              e.currentTarget.form?.requestSubmit()
            }
          }}
          className="min-h-20 resize-none pr-12"
        />
        <Button type="submit" size="icon" aria-label="Send message" disabled={disabled || sending || !text.trim()} className="absolute right-2 bottom-2 rounded-full">
          {sending ? <LoaderIcon className="animate-spin" /> : <ArrowUpIcon />}
        </Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </form>
  )
}

function Header({ children }: { children: React.ReactNode }) {
  return (
    <header className="flex h-16 shrink-0 items-center gap-2 border-b px-4">
      <SidebarTrigger className="-ml-1" />
      <Separator orientation="vertical" className="mr-2 data-[orientation=vertical]:h-4" />
      {children}
    </header>
  )
}

/** A new chat: pick the factory and permission level, then the first message binds the chat to them. */
export function NewChat({
  factories,
  backend,
  permissions,
  onPermissionsChange,
  onCreated,
}: {
  factories: Factory[]
  backend?: ChatBackend
  permissions: PermissionMode
  onPermissionsChange: (mode: PermissionMode) => void
  onCreated: (chat: ChatSummary) => void
}) {
  const active = factories.find((f) => f.active) ?? factories[0]
  const [factory, setFactory] = React.useState<string | undefined>(active?.id)
  React.useEffect(() => {
    if (!factory && active) setFactory(active.id)
  }, [factory, active])
  const chosen = factories.find((f) => f.id === factory)
  const seatText = formatSeat(chosen?.seat)
  return (
    <>
      <Header>
        <span className="text-sm font-medium">New chat</span>
        {seatText && (
          <Badge variant="secondary" data-testid="chat-seat" className="ml-auto font-normal">
            {seatText}
          </Badge>
        )}
      </Header>
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center gap-4 p-4">
          <p className="text-sm text-muted-foreground">Chat with a factory's conductor to write a spec or triage an issue. It runs the factory's spec seat in its folder.</p>
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2">
              <span className="text-sm">Factory</span>
              <Select value={factory} onValueChange={setFactory}>
                <SelectTrigger aria-label="Factory" data-testid="factory-switcher" className="min-w-44">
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
            </div>
            <div className="flex items-center gap-2">
              <span className="text-sm">Permissions</span>
              <PermissionSelect value={permissions} onChange={onPermissionsChange} />
            </div>
          </div>
          {chosen && (
            <p className="truncate text-xs text-muted-foreground" title={chosen.root}>
              {chosen.root}
              {seatText ? ` · ${seatText}` : ""}
              {` · ${formatBackend(backend)}`}
            </p>
          )}
        </div>
        <div className="border-t bg-background">
          <MessageComposer
            disabled={!factory}
            placeholder={chosen ? `Message ${chosen.name}'s conductor` : "Pick a factory first"}
            onSend={async (text) => onCreated(await post<ChatSummary>("/api/chats", { factory, text, permissions }))}
          />
        </div>
      </div>
    </>
  )
}

/** An open chat: its timeline, model info, live permission switcher, Cancel while a turn runs, and the next message. */
export function LiveChat({
  id,
  summary,
  factory,
  backend,
  onStatus,
  onPermissionsChange,
}: {
  id: string
  summary?: ChatSummary
  factory?: Factory
  backend?: ChatBackend
  onStatus: () => void
  onPermissionsChange: (mode: PermissionMode) => void
}) {
  const timeline = useTimeline(chatPath(id))
  React.useEffect(() => {
    onStatus()
  }, [timeline.status, onStatus])
  const [error, setError] = React.useState<string | null>(null)
  const [perm, setPerm] = React.useState<PermissionMode>(summary?.permissions ?? "auto")
  React.useEffect(() => {
    if (summary?.permissions) setPerm(summary.permissions)
  }, [summary?.permissions])
  const seatText = formatSeat(summary?.seat ?? factory?.seat)
  const cancel = async () => {
    setError(null)
    try {
      await post(`${chatPath(id)}/cancel`, {})
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const changePermissions = async (mode: PermissionMode) => {
    setError(null)
    setPerm(mode)
    onPermissionsChange(mode)
    try {
      await post(`${chatPath(id)}/permissions`, { mode })
      onStatus()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <>
      <Header>
        <Breadcrumb className="min-w-0">
          <BreadcrumbList>
            <BreadcrumbItem className="hidden md:block">{factory?.name ?? summary?.factory ?? "chat"}</BreadcrumbItem>
            <BreadcrumbSeparator className="hidden md:block" />
            <BreadcrumbItem>
              <BreadcrumbPage className="truncate">{summary?.title ?? "Chat"}</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <span data-testid="status" className="flex shrink-0 items-center gap-1.5 text-sm text-muted-foreground">
          {timeline.running && <LoaderIcon className="size-3.5 animate-spin" />}
          {timeline.status}
        </span>
        {seatText && (
          <Badge variant="secondary" data-testid="chat-seat" className="hidden shrink-0 font-normal lg:inline-flex" title={seatText}>
            {seatText}
          </Badge>
        )}
        {summary?.backend === "t3" && (
          <Badge variant="outline" data-testid="chat-backend" className="hidden shrink-0 font-normal xl:inline-flex">
            {formatBackend(backend)}
          </Badge>
        )}
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {summary?.t3?.url && (
            <Button variant="outline" size="sm" data-testid="open-in-t3" aria-label="Open in T3 Code" title={summary.t3.url} onClick={() => openT3(summary.t3!.url!)}>
              <ExternalLinkIcon /> <span className="hidden sm:inline">Open in T3 Code</span>
            </Button>
          )}
          {summary && <PermissionSelect value={perm} onChange={changePermissions} compact />}
          {timeline.running && (
            <Button variant="outline" size="sm" onClick={cancel}>
              <SquareIcon /> Cancel
            </Button>
          )}
        </div>
        {error && <span role="alert" className="text-sm text-destructive">{error}</span>}
      </Header>
      <Chat scope={{ chat: id }} timeline={timeline} empty={summary ? "Starting the conductor…" : "This chat is gone: chats live until hq web stops."}>
        <MessageComposer
          disabled={timeline.running || !summary}
          placeholder={timeline.running ? "The conductor is answering" : "Your next message"}
          onSend={async (text) => {
            await post(`${chatPath(id)}/messages`, { text })
          }}
        />
      </Chat>
    </>
  )
}
