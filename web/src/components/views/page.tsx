// The parts every read-only view shares: the header with its breadcrumb, a JSON loader with refresh, empty states,
// warning banners and a plain table.
import * as React from "react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { SidebarTrigger } from "@/components/ui/sidebar"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { getJSON } from "@/lib/api"
import { cn } from "@/lib/utils"
import { CircleAlertIcon, RefreshCwIcon } from "lucide-react"

/** A view's header: the sidebar toggle, the breadcrumb trail and the view's actions on the right. */
export function PageHeader({ trail, actions }: { trail: string[]; actions?: React.ReactNode }) {
  return (
    <header className="flex h-16 shrink-0 items-center gap-2 border-b px-4">
      <SidebarTrigger className="-ml-1" />
      <Separator orientation="vertical" className="mr-2 data-vertical:h-4 data-vertical:self-center" />
      <Breadcrumb className="min-w-0">
        <BreadcrumbList>
          {trail.map((part, i) =>
            i < trail.length - 1 ? (
              <React.Fragment key={i}>
                <BreadcrumbItem className="hidden md:block">{part}</BreadcrumbItem>
                <BreadcrumbSeparator className="hidden md:block" />
              </React.Fragment>
            ) : (
              <BreadcrumbItem key={i}>
                <BreadcrumbPage>{part}</BreadcrumbPage>
              </BreadcrumbItem>
            ),
          )}
        </BreadcrumbList>
      </Breadcrumb>
      <div className="ml-auto flex items-center gap-2">{actions}</div>
    </header>
  )
}

/** A view: its header, then the body in a centred column, `max-w-6xl` and `p-4 md:p-6` unless `width` and `pad` say
 * otherwise. */
export function Page({
  trail,
  actions,
  width = "max-w-6xl",
  pad = "p-4 md:p-6",
  children,
}: {
  trail: string[]
  actions?: React.ReactNode
  width?: string
  pad?: string
  children: React.ReactNode
}) {
  return (
    <>
      <PageHeader trail={trail} actions={actions} />
      <div className="flex-1 overflow-y-auto">
        <div className={cn("mx-auto w-full space-y-6", pad, width)}>{children}</div>
      </div>
    </>
  )
}

export type JSONState<T> = {
  data: T | null
  error: string | null
  loading: boolean
  reload: (refresh?: boolean) => Promise<void>
}

/** GET a JSON endpoint; `reload(true)` asks the server to read GitHub again rather than use its cache. */
export function useJSON<T>(
  path: string,
  { reloadOnFocus = false, enabled = true }: { reloadOnFocus?: boolean; enabled?: boolean } = {},
): JSONState<T> {
  const [data, setData] = React.useState<T | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [loading, setLoading] = React.useState(enabled)
  // Only the newest request may set the state: a slow answer for a query the page has left, such as Everyone after
  // a switch back to Mine, is dropped.
  const latest = React.useRef(0)
  const inFlight = React.useRef(false)
  const reload = React.useCallback(
    (refresh = false) => {
      const id = ++latest.current
      const mine = () => id === latest.current
      inFlight.current = true
      setLoading(true)
      setError(null)
      const url = refresh ? `${path}${path.includes("?") ? "&" : "?"}refresh=1` : path
      return getJSON<T>(url)
        .then((d) => {
          if (mine()) setData(d)
        })
        .catch((e: Error) => {
          if (mine()) setError(e.message)
        })
        .finally(() => {
          if (mine()) {
            inFlight.current = false
            setLoading(false)
          }
        })
    },
    [path],
  )
  React.useEffect(() => {
    if (!enabled) {
      setLoading(false)
      return
    }
    setData(null)
    void reload()
    return () => {
      latest.current += 1
      inFlight.current = false
    }
  }, [reload, enabled])
  React.useEffect(() => {
    if (!reloadOnFocus || !enabled) return
    const onVisible = () => {
      if (document.visibilityState === "visible" && !inFlight.current) void reload(false)
    }
    const onFocus = () => {
      if (!inFlight.current) void reload(false)
    }
    document.addEventListener("visibilitychange", onVisible)
    window.addEventListener("focus", onFocus)
    return () => {
      document.removeEventListener("visibilitychange", onVisible)
      window.removeEventListener("focus", onFocus)
    }
  }, [reload, reloadOnFocus, enabled])
  return { data, error, loading, reload }
}

/** Relative age while within the hour ("Read just now", "Read 3 min ago"), then local clock time. */
function formatReadAt(at: string, now: number): string | null {
  const ms = Date.parse(at)
  if (Number.isNaN(ms)) return null
  const sec = Math.max(0, Math.floor((now - ms) / 1000))
  if (sec < 60) return "Read just now"
  if (sec < 3600) return `Read ${Math.floor(sec / 60)} min ago`
  const d = new Date(ms)
  const clock = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
  if (d.toDateString() === new Date(now).toDateString()) return `Read at ${clock}`
  const day = d.toLocaleDateString(undefined, { month: "short", day: "numeric" })
  return `Read ${day} ${clock}`
}

/** When a GitHub-backed list was last read; updates locally as time passes without fetching. */
export function ReadAt({ at }: { at?: string | null }) {
  const [now, setNow] = React.useState(() => Date.now())
  React.useEffect(() => {
    if (!at) return
    const tick = () => setNow(Date.now())
    tick()
    const timer = setInterval(tick, 15_000)
    const onVisible = () => {
      if (document.visibilityState === "visible") tick()
    }
    document.addEventListener("visibilitychange", onVisible)
    return () => {
      clearInterval(timer)
      document.removeEventListener("visibilitychange", onVisible)
    }
  }, [at])
  if (!at) return null
  const label = formatReadAt(at, now)
  if (!label) return null
  const full = new Date(at).toLocaleTimeString()
  return (
    <time
      dateTime={at}
      title={`GitHub read at ${full}`}
      data-testid="read-at"
      className="whitespace-nowrap text-xs text-muted-foreground tabular-nums"
    >
      {label}
    </time>
  )
}

export function RefreshButton({ loading, onClick }: { loading: boolean; onClick: () => void }) {
  return (
    <Button variant="outline" size="sm" onClick={onClick} disabled={loading} data-testid="refresh">
      <RefreshCwIcon className={loading ? "animate-spin" : undefined} /> Refresh
    </Button>
  )
}

/** The view's body once loaded: a skeleton while it loads, an error banner if it failed. */
export function Loaded<T>({ state, children }: { state: { data: T | null; error: string | null }; children: (data: T) => React.ReactNode }) {
  if (state.error) return <Warnings title="Could not load this view" items={[state.error]} />
  if (!state.data) return <Skeleton className="h-40 w-full" />
  return <>{children(state.data)}</>
}

export function Warnings({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null
  return (
    <Alert variant="destructive" data-testid="warnings">
      <CircleAlertIcon />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        {items.map((item, i) => (
          <p key={i} className="break-all">
            {item}
          </p>
        ))}
      </AlertDescription>
    </Alert>
  )
}

export function Empty({ children }: { children: React.ReactNode }) {
  return (
    <p data-testid="empty" className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
      {children}
    </p>
  )
}

export function Section({ title, children, actions }: { title: string; children: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <div className="flex items-center gap-2">
        <h2 className="text-base font-semibold">{title}</h2>
        <div className="ml-auto flex items-center gap-2">{actions}</div>
      </div>
      {children}
    </section>
  )
}

const cell = (v: unknown) =>
  v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v)

/** A plain table of headers and rows, as `hq` prints them. */
export function DataTable({ headers, rows, label }: { headers: string[]; rows: unknown[][]; label?: string }) {
  return (
    <div className="rounded-lg border">
      <Table aria-label={label}>
        <TableHeader>
          <TableRow>
            {headers.map((h) => (
              <TableHead key={h}>{h}</TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row, i) => (
            <TableRow key={i}>
              {row.map((v, j) => (
                <TableCell key={j}>{cell(v)}</TableCell>
              ))}
            </TableRow>
          ))}
          {rows.length === 0 && (
            <TableRow>
              <TableCell colSpan={headers.length} className="text-center text-muted-foreground">
                No rows
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  )
}
