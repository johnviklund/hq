// The global views across every local factory: Inbox, Activity and Settings.
import * as React from "react"

import { StatusIcon } from "@/components/app-sidebar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { PermissionSelect } from "@/components/live-chat"
import { formatBackend, post, type ChatBackend, type FeedItem, type Factory, type Inbox as InboxData, type PermissionMode, type State, type T3Auth } from "@/lib/api"
import { ExternalLinkIcon } from "lucide-react"
import { DataTable, Empty, Loaded, Page, RefreshButton, Section, useJSON, Warnings } from "./page"

const factoryName = (factories: Factory[], id: string | null | undefined) =>
  factories.find((f) => f.id === id)?.name ?? id ?? ""

const itemRef = (i: FeedItem) => (i.kind === "issue" ? `${i.repo}#${i.number}` : `${i.repo} PR #${i.number}`)

/** Queue or feed items: column, reference, title, the factory when asked, a GitHub link and the item's actions. */
export function ItemTable({
  items,
  factories,
  actions,
  label,
}: {
  items: FeedItem[]
  factories?: Factory[]
  actions?: (item: FeedItem) => React.ReactNode
  label: string
}) {
  if (!items.length) return <Empty>Nothing here.</Empty>
  return (
    <div className="rounded-lg border">
      <Table aria-label={label}>
        <TableHeader>
          <TableRow>
            <TableHead>Column</TableHead>
            {factories && <TableHead>Factory</TableHead>}
            <TableHead>Item</TableHead>
            <TableHead className="w-full">Title</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((i) => (
            <TableRow key={`${i.factory ?? ""}${itemRef(i)}`} data-testid="item">
              <TableCell>
                <Badge variant="outline">
                  {i.column}
                  {i.order ? ` ${i.order}` : ""}
                </Badge>
              </TableCell>
              {factories && <TableCell>{factoryName(factories, i.factory)}</TableCell>}
              <TableCell className="font-mono text-xs">{itemRef(i)}</TableCell>
              <TableCell className="max-w-0 whitespace-normal">
                <span className="line-clamp-2">{i.title}</span>
                {i.run && (
                  <span className="block text-xs text-muted-foreground">
                    run: {[i.run.stage, i.run.seat, i.run.reason && `stop: ${i.run.reason}`].filter(Boolean).join(" · ")}
                  </span>
                )}
              </TableCell>
              <TableCell>
                <div className="flex justify-end gap-1">
                  {actions?.(i)}
                  {i.url && (
                    <Button variant="ghost" size="icon" asChild>
                      <a href={i.url} target="_blank" rel="noreferrer" aria-label={`Open ${itemRef(i)} on GitHub`}>
                        <ExternalLinkIcon />
                      </a>
                    </Button>
                  )}
                </div>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

export function Inbox({ state, onOpen }: { state: State; onOpen: (id: string) => void }) {
  const [everyone, setEveryone] = React.useState(false)
  const inbox = useJSON<InboxData>(`/api/inbox${everyone ? "?everyone=1" : ""}`)
  return (
    <Page
      trail={["Inbox"]}
      actions={
        <>
          <Tabs value={everyone ? "everyone" : "mine"} onValueChange={(v) => setEveryone(v === "everyone")}>
            <TabsList data-testid="everyone-toggle">
              <TabsTrigger value="mine">Mine</TabsTrigger>
              <TabsTrigger value="everyone">Everyone</TabsTrigger>
            </TabsList>
          </Tabs>
          <RefreshButton loading={inbox.loading} onClick={() => inbox.reload(true)} />
        </>
      }
    >
      <Loaded state={inbox}>
        {(data) => (
          <>
            <Warnings title="Some of GitHub could not be read" items={data.errors} />
            <Section title="Waiting runs">
              {data.runs.length ? (
                <ul className="divide-y rounded-lg border" data-testid="waiting-runs">
                  {data.runs.map((t) => (
                    <li key={t.id}>
                      <button
                        type="button"
                        className="flex w-full items-start gap-3 p-3 text-left hover:bg-muted/50 [&_svg]:mt-0.5 [&_svg]:size-4 [&_svg]:shrink-0"
                        onClick={() => onOpen(t.id)}
                      >
                        <StatusIcon status={t.status} />
                        <span className="min-w-0 flex-1">
                          <span className="font-medium">{t.id}</span>
                          <span className="block truncate text-sm text-muted-foreground">{t.question?.split("\n")[0]}</span>
                        </span>
                        <Badge variant="secondary">{factoryName(state.factories, t.factory)}</Badge>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <Empty>No conductor run waits for you.</Empty>
              )}
            </Section>
            <Section title={data.person ? `Waiting on ${data.person}` : "Waiting on anyone"}>
              <ItemTable
                label="Queue"
                items={data.items}
                factories={state.factories}
                actions={(i) =>
                  i.kind === "issue" && (
                    <Button variant="outline" size="sm" onClick={() => onOpen(`${i.repo}#${i.number}`)}>
                      Open
                    </Button>
                  )
                }
              />
            </Section>
          </>
        )}
      </Loaded>
    </Page>
  )
}

type Entry = { id: string; kind: "Run" | "Chat"; title: string; factory: string | null; status: string; active: boolean }

export function Activity({ state, onOpen }: { state: State; onOpen: (id: string) => void }) {
  const [factory, setFactory] = React.useState("all")
  const [status, setStatus] = React.useState("all")
  const entries: Entry[] = [
    ...state.threads.map((t) => ({ id: t.id, kind: "Run" as const, title: t.id, factory: t.factory, status: t.status, active: t.active })),
    ...state.chats.map((c) => ({ id: c.id, kind: "Chat" as const, title: c.title, factory: c.factory, status: c.status, active: c.active })),
  ]
  const statuses = [...new Set(entries.map((e) => e.status))].sort()
  const shown = entries.filter((e) => (factory === "all" || e.factory === factory) && (status === "all" || e.status === status))
  return (
    <Page
      trail={["Activity"]}
      actions={
        <>
          <Select value={factory} onValueChange={setFactory}>
            <SelectTrigger aria-label="Factory" data-testid="factory-filter" className="h-8 min-w-36 text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All factories</SelectItem>
              {state.factories.map((f) => (
                <SelectItem key={f.id} value={f.id}>
                  {f.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={status} onValueChange={setStatus}>
            <SelectTrigger aria-label="Status" data-testid="status-filter" className="h-8 min-w-28 text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All statuses</SelectItem>
              {statuses.map((s) => (
                <SelectItem key={s} value={s}>
                  {s}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </>
      }
    >
      {shown.length ? (
        <ul className="divide-y rounded-lg border" data-testid="activity">
          {shown.map((e) => (
            <li key={e.id}>
              <button
                type="button"
                className="flex w-full items-center gap-3 p-3 text-left hover:bg-muted/50 [&_svg]:size-4 [&_svg]:shrink-0"
                onClick={() => onOpen(e.id)}
              >
                <StatusIcon status={e.status as Parameters<typeof StatusIcon>[0]["status"]} />
                <Badge variant="outline">{e.kind}</Badge>
                <span className="min-w-0 flex-1 truncate font-medium">{e.title}</span>
                <span className="text-sm text-muted-foreground">{e.status}</span>
                <Badge variant="secondary">{factoryName(state.factories, e.factory)}</Badge>
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>No conductor runs or live chats match.</Empty>
      )}
    </Page>
  )
}

type SettingsData = {
  url: string
  allowed_hosts: string[]
  factories_file: string
  factories: { id: string; name: string; root: string; source: string; active: boolean }[]
  skipped: { entry: string; warning: string }[]
  default_permissions: PermissionMode
  chat_backend: ChatBackend
  overrides: Record<string, string | null>
}

export function GlobalSettings() {
  const settings = useJSON<SettingsData>("/api/settings")
  return (
    <Page trail={["Settings"]}>
      <Loaded state={settings}>
        {(s) => (
          <>
            <Section title="Factories">
              <DataTable
                label="Factories"
                headers={["Name", "Id", "Folder", "Source", "Active"]}
                rows={s.factories.map((f) => [f.name, f.id, f.root, f.source, f.active ? "yes" : ""])}
              />
              <Warnings
                title={`Skipped entries in ${s.factories_file}`}
                items={s.skipped.map((x) => `${x.entry}: ${x.warning}`)}
              />
            </Section>
            <DefaultPermissions mode={s.default_permissions} file={s.factories_file} reload={settings.reload} />
            <Section title="Server">
              <DataTable
                label="Server"
                headers={["Setting", "Value"]}
                rows={[
                  ["Bind URL", s.url],
                  ["--allow-host", s.allowed_hosts.join(", ") || "none"],
                  ["Factories file", s.factories_file],
                  ["Chat backend", formatBackend(s.chat_backend)],
                  ...(s.chat_backend.backend === "t3"
                    ? [
                        ["T3 Code endpoint", s.chat_backend.endpoint ?? ""],
                        ["T3 Code open mode", s.chat_backend.open_mode ?? "web"],
                      ]
                    : []),
                  ...Object.entries(s.overrides).map(([flag, v]) => [flag, v ?? "not set"]),
                ]}
              />
            </Section>
            {s.chat_backend.backend === "t3" && s.chat_backend.auth && (
              <T3SignIn backend={s.chat_backend} auth={s.chat_backend.auth} reload={settings.reload} />
            )}
          </>
        )}
      </Loaded>
    </Page>
  )
}

/** Default chat permissions for new chats: saved to factories.yml and used at once, with no restart. */
function DefaultPermissions({ mode, file, reload }: { mode: PermissionMode; file: string; reload: () => void }) {
  const [value, setValue] = React.useState(mode)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  React.useEffect(() => setValue(mode), [mode])
  const change = async (next: PermissionMode) => {
    setValue(next)
    setBusy(true)
    setError(null)
    try {
      await post("/api/settings/permissions", { mode: next })
      reload()
    } catch (e) {
      setValue(mode)
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Section title="Chats">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm font-medium">Default chat permissions</span>
        <PermissionSelect
          value={value}
          onChange={change}
          disabled={busy}
          label="Default chat permissions"
          testId="default-permission-select"
        />
        <span className="text-sm text-muted-foreground">New chats start with this. Saved to {file}.</span>
      </div>
      {error && <Warnings title="Default chat permissions" items={[error]} />}
    </Section>
  )
}

/** T3 Code's sign-in: its state, and Sign in or Sign out without restarting hq web. Never shows a token. */
function T3SignIn({ backend, auth, reload }: { backend: ChatBackend; auth: T3Auth; reload: () => void }) {
  const [busy, setBusy] = React.useState(false)
  const [waiting, setWaiting] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  // While the sign-in tab is open, look again every 2 seconds until hq web holds a token, for up to 5 minutes.
  React.useEffect(() => {
    if (!waiting) return
    if (auth.signed_in) {
      setWaiting(false)
      return
    }
    const tick = window.setInterval(reload, 2000)
    const stop = window.setTimeout(() => setWaiting(false), 300_000)
    return () => {
      window.clearInterval(tick)
      window.clearTimeout(stop)
    }
  }, [waiting, auth.signed_in, reload])
  const signIn = async () => {
    const tab = window.open("about:blank", "_blank")
    setBusy(true)
    setError(null)
    try {
      const found = await post<{ authorize_url: string }>("/api/t3/login", {})
      if (tab) tab.location.href = found.authorize_url
      else window.open(found.authorize_url, "_blank")
      setWaiting(true)
    } catch (e) {
      tab?.close()
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const signOut = async () => {
    setBusy(true)
    setError(null)
    try {
      const done = await post<{ warning: string | null }>("/api/t3/logout", {})
      if (done.warning) setError(done.warning)
      reload()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const variable = "$" + auth.token_env
  const state =
    auth.source === "env"
      ? `Signed in with ${variable}`
      : auth.signed_in
        ? "Signed in with OAuth"
        : waiting
          ? "Waiting for the sign-in tab"
          : "Signed out"
  const token =
    auth.source === "env"
      ? `from ${variable}, which overrides the sign-in`
      : auth.signed_in
        ? `stored in ${auth.file}`
        : "none"
  return (
    <Section
      title="T3 Code"
      actions={
        auth.source === "oauth" ? (
          <Button variant="outline" size="sm" data-testid="t3-sign-out" onClick={signOut} disabled={busy}>
            Sign out
          </Button>
        ) : (
          <Button size="sm" data-testid="t3-sign-in" onClick={signIn} disabled={busy}>
            Sign in
          </Button>
        )
      }
    >
      <DataTable
        label="T3 Code"
        headers={["Setting", "Value"]}
        rows={[
          ["Endpoint", backend.endpoint ?? ""],
          ["Open mode", backend.open_mode ?? "web"],
          ["Sign-in", state],
          ["Token", token],
        ]}
      />
      <p data-testid="t3-auth-state" className="sr-only">
        {state}
      </p>
      {error && <Warnings title="T3 Code sign-in" items={[error]} />}
    </Section>
  )
}
