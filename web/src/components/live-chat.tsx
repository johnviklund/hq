// Sessions with a local factory's conductor: the composer every session shares, and an open session.
import * as React from "react"

import { Chat, useTimeline } from "@/components/chat"
import { Badge } from "@/components/ui/badge"
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupTextarea } from "@/components/ui/input-group"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { SidebarTrigger } from "@/components/ui/sidebar"
import { chatPath, formatBackend, formatSeat, openT3, post, type ChatBackend, type ChatSummary, type Factory, type PermissionMode } from "@/lib/api"
import { cn } from "@/lib/utils"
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
  className,
  id,
  describedBy,
}: {
  value: PermissionMode
  onChange: (mode: PermissionMode) => void
  disabled?: boolean
  compact?: boolean
  label?: string
  testId?: string
  className?: string
  /** For a visible label's htmlFor, and the help that describes the choice. */
  id?: string
  describedBy?: string
}) {
  return (
    <Select value={value} onValueChange={(v) => onChange(v as PermissionMode)} disabled={disabled}>
      <SelectTrigger
        id={id}
        aria-label={label}
        aria-describedby={describedBy}
        data-testid={testId}
        className={cn(compact ? "h-8 w-auto min-w-36 text-xs" : "min-w-44", className)}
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

/** The session composer: a textarea with its bar under it. Enter sends, Shift+Enter makes a new line. `toolbar`
 * fills the bar's left side, such as Home's factory and permission pickers. */
export function SessionComposer({
  disabled,
  placeholder,
  onSend,
  toolbar,
  hint,
  autoFocus,
  className,
}: {
  disabled: boolean
  placeholder: string
  onSend: (text: string) => Promise<void>
  toolbar?: React.ReactNode
  hint?: React.ReactNode
  autoFocus?: boolean
  className?: string
}) {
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
    <form onSubmit={send} className={cn("w-full space-y-2", className)} aria-label="Message">
      <InputGroup className="rounded-xl bg-background shadow-xs has-disabled:bg-background has-disabled:opacity-100 has-[textarea:disabled]:bg-input/50 has-[textarea:disabled]:opacity-50">
        <InputGroupTextarea
          aria-label="Your message"
          placeholder={placeholder}
          disabled={disabled}
          value={text}
          autoFocus={autoFocus}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              e.currentTarget.form?.requestSubmit()
            }
          }}
          className="max-h-60 min-h-16 px-3.5 pt-3 text-sm md:text-sm"
        />
        <InputGroupAddon align="block-end" className="gap-1 px-2 pb-2">
          {toolbar}
          <div className="ml-auto flex items-center gap-2">
            {hint && <span className="hidden text-xs font-normal text-muted-foreground md:inline">{hint}</span>}
            <InputGroupButton
              type="submit"
              variant="default"
              size="icon-sm"
              aria-label="Send message"
              disabled={disabled || sending || !text.trim()}
              className="rounded-full"
            >
              {sending ? <LoaderIcon className="animate-spin" /> : <ArrowUpIcon />}
            </InputGroupButton>
          </div>
        </InputGroupAddon>
      </InputGroup>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </form>
  )
}

function Header({ children }: { children: React.ReactNode }) {
  return (
    <header className="flex h-16 shrink-0 items-center gap-2 border-b px-4">
      <SidebarTrigger className="-ml-1" />
      <Separator orientation="vertical" className="mr-2 data-vertical:h-4 data-vertical:self-center" />
      {children}
    </header>
  )
}

/** An open session: its timeline, model info, live permission switcher, Cancel while a turn runs, and the next message. */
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
            <BreadcrumbItem className="hidden md:block">{factory?.name ?? summary?.factory ?? "Session"}</BreadcrumbItem>
            <BreadcrumbSeparator className="hidden md:block" />
            <BreadcrumbItem>
              <BreadcrumbPage className="truncate">{summary?.title ?? "Session"}</BreadcrumbPage>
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
      <Chat scope={{ chat: id }} timeline={timeline} empty={summary ? "Starting the conductor…" : "This session is gone: sessions live until hq web stops."}>
        <SessionComposer
          className="mx-auto max-w-3xl p-3 md:p-4"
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
