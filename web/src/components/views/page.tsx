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
import { CircleAlertIcon, RefreshCwIcon } from "lucide-react"

export function Page({ trail, actions, children }: { trail: string[]; actions?: React.ReactNode; children: React.ReactNode }) {
  return (
    <>
      <header className="flex h-16 shrink-0 items-center gap-2 border-b px-4">
        <SidebarTrigger className="-ml-1" />
        <Separator orientation="vertical" className="mr-2 data-[orientation=vertical]:h-4" />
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
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-6xl space-y-6 p-4 md:p-6">{children}</div>
      </div>
    </>
  )
}

/** GET a JSON endpoint; `reload(true)` asks the server to read GitHub again rather than use its cache. */
export function useJSON<T>(path: string) {
  const [data, setData] = React.useState<T | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [loading, setLoading] = React.useState(true)
  // Only the newest request may set the state: a slow answer for a query the page has left, such as Everyone after
  // a switch back to Mine, is dropped.
  const latest = React.useRef(0)
  const reload = React.useCallback(
    (refresh = false) => {
      const id = ++latest.current
      const mine = () => id === latest.current
      setLoading(true)
      setError(null)
      const url = refresh ? `${path}${path.includes("?") ? "&" : "?"}refresh=1` : path
      return getJSON<T>(url)
        .then((d) => mine() && setData(d))
        .catch((e: Error) => mine() && setError(e.message))
        .finally(() => mine() && setLoading(false))
    },
    [path],
  )
  React.useEffect(() => {
    setData(null)
    reload()
  }, [reload])
  return { data, error, loading, reload }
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
