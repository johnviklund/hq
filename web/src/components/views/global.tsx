// The global views across every local factory: Settings, in the same grouped rows as a factory's Settings.
import * as React from "react"

import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { PermissionSelect } from "@/components/live-chat"
import { formatBackend, post, type ChatBackend, type PermissionMode, type T3Auth } from "@/lib/api"
import { useNotifications } from "@/lib/notifications"
import { Badge } from "@/components/ui/badge"
import { ChevronRightIcon } from "lucide-react"
import { Group, Setting } from "./config-forms"
import { HqPolicyRows, type HqPolicy } from "./hq-panel"
import { Loaded, Page, useJSON } from "./page"

type SettingsData = {
  url: string
  allowed_hosts: string[]
  factories_file: string
  factories: { id: string; name: string; root: string; source: string; active: boolean }[]
  skipped: { entry: string; warning: string }[]
  /** The host's HQ from --hq, $HQ_ORG or factories.yml `hq:`, read-only; each factory's checkout comes from `paths:`
   * in factories.yml, else a folder beside the HQ checkout. */
  hq: {
    file: string
    path: string | null
    source: string | null
    repo: string | null
    name: string | null
    factories: { repo: string; checkout: string | null }[]
    policy: HqPolicy
    owners: string[]
    docs: Record<string, string>
    vault: string[]
    warning: string | null
  }
  /** Every HQ on this host, read-only: `hq:` and the `hqs:` entries in factories.yml. hq web serves only the default
   * one's factories; `path` is null for a factory with no checkout. */
  hqs: (HostEntry & { default: boolean; factories: HostEntry[] })[]
  default_permissions: PermissionMode
  chat_backend: ChatBackend
  overrides: Record<string, string | null>
}

type HostEntry = {
  id: string
  name: string
  repo: string | null
  path: string | null
  status: "ok" | "unavailable" | "conflict"
  reason: string | null
}

/** `hq org list`'s reason codes in words. */
const REASON: Record<string, string> = {
  missing_checkout: "No local checkout.",
  invalid_org: "Its org.yml is missing or invalid.",
  path_reused: "Its path now holds another repo.",
  remote_changed: "Its GitHub remote is not the registered one.",
  root_changed: "Its history has another root commit than the registered one.",
  second_clone: "Another entry points at a second clone of the same HQ.",
  copied_root: "Another entry points at a copy with the same root commit.",
  symlink_alias: "Its path is a symlink, not the checkout itself.",
  worktree_alias: "Its path is a linked worktree, not the main checkout.",
  repo_claimed: "Another entry claims the same GitHub repo.",
  scope_claimed: "Another entry claims the same vault scope.",
  id_claimed: "Another entry has the same ID.",
  scope_retired: "Its ID or vault scope belongs to an HQ that was unregistered.",
  invalid_factory: "The checkout has no valid hq.yml.",
  origin_mismatch: "The checkout belongs to another repo.",
  claimed_twice: "More than one HQ lists this factory.",
}

const STATUS = { ok: "OK", unavailable: "Unavailable", conflict: "Conflict" }

const SOURCE: Record<string, string> = {
  "--root": "The active factory: --root, $HQ_ROOT or the folder hq web started in",
  "--factory": "From a --factory flag",
  "org.yml": "Listed in your HQ's org.yml",
}

/** A path or address as data: mono, and allowed to break anywhere so it never pushes the page wide. */
const Path = ({ children }: { children: React.ReactNode }) => <span className="font-mono text-xs [overflow-wrap:anywhere]">{children}</span>

export function GlobalSettings() {
  const settings = useJSON<SettingsData>("/api/settings")
  return (
    <Page trail={["Settings"]} width="max-w-3xl">
      <Loaded state={settings}>
        {(s) => {
          const set = Object.entries(s.overrides).filter(([, v]) => v)
          const unset = Object.entries(s.overrides)
            .filter(([, v]) => !v)
            .map(([flag]) => flag)
          return (
            <div className="space-y-10 pb-10">
              <p className="text-sm text-muted-foreground">
                Settings for this hq web and every factory it serves. Each factory's own settings are under its Settings.
              </p>

              <Group title="Sessions">
                <DefaultPermissions
                  mode={s.default_permissions}
                  pinned={!!s.overrides["--chat-permissions"]}
                  reload={settings.reload}
                />
                <BrowserNotifications />
                <Setting
                  label="Backend"
                  help={
                    s.chat_backend.backend === "t3"
                      ? "Sessions run as T3 Code threads."
                      : s.chat_backend.backend === "off"
                        ? `${s.chat_backend.notice} The setting is --t3-url, $HQ_T3_URL or t3.url in factories.yml.`
                        : "Sessions run as ACP sessions on this machine."
                  }
                >
                  <span className="text-sm sm:float-right">{formatBackend(s.chat_backend).split(" · ")[0]}</span>
                </Setting>
                {s.chat_backend.backend === "t3" && (
                  <>
                    <Setting label="T3 Code endpoint" help="The T3 Code server's HTTP MCP endpoint." stack>
                      <Path>{s.chat_backend.endpoint ?? ""}</Path>
                    </Setting>
                    <Setting label="Opens in" help="Where Open in T3 Code takes you.">
                      <span className="text-sm sm:float-right">
                        {s.chat_backend.open_mode === "desktop" ? "The desktop app" : "The browser"}
                      </span>
                    </Setting>
                    {s.chat_backend.auth && (
                      <T3SignIn auth={s.chat_backend.auth} reload={settings.reload} />
                    )}
                  </>
                )}
              </Group>

              <Group title="Factories" help="Every local factory this hq web serves.">
                {s.factories.map((f) => (
                  <li key={f.id} className="flex items-start gap-3 px-4 py-3" data-testid="factory">
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium">{f.name}</span>
                        {f.id !== f.name && <code className="font-mono text-[11px] text-muted-foreground">{f.id}</code>}
                        {f.active && <Badge variant="secondary">Active</Badge>}
                      </div>
                      <p className="text-xs text-muted-foreground">
                        <Path>{f.root}</Path>
                      </p>
                      <p className="text-xs text-muted-foreground">{SOURCE[f.source] ?? f.source}</p>
                    </div>
                    <Button variant="ghost" size="sm" className="-my-1 shrink-0 text-muted-foreground" asChild>
                      <a href={`#f/${f.id}/settings`}>
                        Settings <span className="sr-only">of {f.name}</span>
                        <ChevronRightIcon aria-hidden />
                      </a>
                    </Button>
                  </li>
                ))}
                {s.skipped.map((x) => (
                  <li key={x.entry} className="px-4 py-3 text-xs text-amber-700 dark:text-amber-400" data-testid="skipped">
                    Skipped <Path>{x.entry}</Path> from org.yml: {x.warning}
                  </li>
                ))}
              </Group>

              <Group
                title="HQ"
                help={
                  <>
                    The organization that runs these factories: its repo's{" "}
                    <code className="font-mono text-xs">org.yml</code>, read fresh on each load. hq web never edits it;
                    change the HQ with a commit in its repo.
                  </>
                }
              >
                {s.hq.warning && (
                  <li role="alert" className="px-4 py-3 text-xs text-amber-700 dark:text-amber-400" data-testid="hq-warning">
                    Cannot read the HQ: {s.hq.warning}
                  </li>
                )}
                {!s.hq.path && !s.hq.warning && (
                  <li className="px-4 py-3 text-sm text-muted-foreground" data-testid="hq-empty">
                    No HQ: each factory stands alone. To run them under one, set{" "}
                    <code className="font-mono text-xs">hq:</code> to your HQ checkout in <Path>{s.hq.file}</Path>, or
                    set <code className="font-mono text-xs">$HQ_ORG</code>.
                  </li>
                )}
                {s.hq.path && (
                  <>
                    <Setting label="HQ checkout" yamlKey="hq" help={`From ${s.hq.source}.`} stack>
                      <span data-testid="hq-path">
                        <Path>{s.hq.path}</Path>
                      </span>
                    </Setting>
                    {s.hq.name && (
                      <Setting label="Name" help={s.hq.repo ? `The HQ repo is ${s.hq.repo}.` : "The HQ checkout has no GitHub origin."}>
                        <span className="text-sm sm:float-right" data-testid="hq-name">
                          {s.hq.name}
                        </span>
                      </Setting>
                    )}
                  </>
                )}
                {s.hq.path && !s.hq.warning && (
                  <>
                    <li className="space-y-1 px-4 py-3" data-testid="hq-factories">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium">Factories</span>
                        <code className="font-mono text-[11px] text-muted-foreground">factories</code>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        Each checkout comes from <code className="font-mono">paths:</code> in factories.yml, else a
                        folder beside the HQ checkout.
                      </p>
                      <ul className="space-y-1">
                        {s.hq.factories.map((f) => (
                          <li key={f.repo} className="text-xs" data-testid="hq-factory">
                            <span className="font-mono">{f.repo}</span>{" "}
                            {f.checkout ? (
                              <span className="text-muted-foreground">
                                <Path>{f.checkout}</Path>
                              </span>
                            ) : (
                              <span className="text-amber-700 dark:text-amber-400">no local checkout</span>
                            )}
                          </li>
                        ))}
                        {!s.hq.factories.length && <li className="text-xs text-muted-foreground">None listed.</li>}
                      </ul>
                    </li>
                    <HqPolicyRows hq={s.hq} />
                  </>
                )}
              </Group>

              {s.hqs.length > 0 && (
                <Group
                  title="HQs on this host"
                  help={
                    <>
                      Every HQ that factories.yml names in <code className="font-mono text-xs">hq:</code> and{" "}
                      <code className="font-mono text-xs">hqs:</code>, with the factories its org.yml lists. This hq web
                      serves the default HQ's factories; the others are only listed. Change the list with{" "}
                      <code className="font-mono text-xs">hq org register</code>,{" "}
                      <code className="font-mono text-xs">update</code> and{" "}
                      <code className="font-mono text-xs">unregister</code>.
                    </>
                  }
                >
                  {s.hqs.map((o, n) => (
                    <li key={`${o.id}-${n}`} className="space-y-3 px-4 py-3" data-testid="host-hq" data-status={o.status}>
                      <HostRow entry={o} isDefault={o.default} />
                      {o.factories.length > 0 && (
                        <ul aria-label={`Factories of ${o.name}`} className="space-y-3 border-l pl-3">
                          {o.factories.map((f) => (
                            <li key={f.id} data-testid="host-factory" data-status={f.status}>
                              <HostRow entry={o.status === "ok" ? f : { ...f, reason: "Its HQ cannot be used." }} />
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  ))}
                </Group>
              )}

              <Group title="Server">
                <Setting label="Address" help="hq web serves on 127.0.0.1 only." stack>
                  <Path>{s.url}</Path>
                </Setting>
                <Setting
                  label="Allowed hosts"
                  help="Other Host names the server answers, from --allow-host. None: only 127.0.0.1 and localhost."
                >
                  <span className="text-sm sm:float-right">
                    {s.allowed_hosts.length ? <Path>{s.allowed_hosts.join(", ")}</Path> : "None"}
                  </span>
                </Setting>
                <Setting
                  label="Factories file"
                  help="Points at your HQ checkout, registers other HQs, maps factory checkouts, and holds the default permissions and any T3 Code settings."
                  stack
                >
                  <Path>{s.factories_file}</Path>
                </Setting>
              </Group>

              <Group
                title="Conductor and session flags"
                help="Set when hq web starts: which conductor runs and what is passed to it, and the session settings. Changing one means starting hq web again."
              >
                {set.map(([flag, value]) => (
                  <li key={flag} className="space-y-0.5 px-4 py-3" data-testid="flag">
                    <code className="font-mono text-sm">{flag}</code>
                    <p className="text-xs text-muted-foreground">
                      <Path>{value}</Path>
                    </p>
                  </li>
                ))}
                {!set.length && (
                  <li className="px-4 py-3 text-sm text-muted-foreground">
                    None set: hq web uses its defaults for <span className="font-mono text-xs">{unset.join(", ")}</span>.
                  </li>
                )}
              </Group>
            </div>
          )
        }}
      </Loaded>
    </Page>
  )
}

/** One HQ or factory of the host list: its status is a word, so it never rests on color. */
function HostRow({ entry, isDefault }: { entry: HostEntry; isDefault?: boolean }) {
  return (
    <div className="min-w-0 space-y-0.5">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="min-w-0 text-sm font-medium [overflow-wrap:anywhere]">{entry.name}</span>
        {isDefault && <Badge variant="secondary">Default</Badge>}
        <Badge variant={entry.status === "ok" ? "outline" : "destructive"}>{STATUS[entry.status]}</Badge>
      </div>
      {entry.reason && <p className="text-xs">{REASON[entry.reason] ?? entry.reason}</p>}
      <p className="text-xs text-muted-foreground">
        <Path>{entry.id}</Path>
      </p>
      <p className="text-xs text-muted-foreground">{entry.repo ? <Path>{entry.repo}</Path> : "No GitHub remote"}</p>
      {entry.path && (
        <p className="text-xs text-muted-foreground">
          <Path>{entry.path}</Path>
        </p>
      )}
    </div>
  )
}

/** Default session permissions for new sessions: saved to factories.yml and used at once, with no restart. */
function DefaultPermissions({ mode, pinned, reload }: { mode: PermissionMode; pinned: boolean; reload: () => void }) {
  const id = React.useId()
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
    <Setting
      label="Default session permissions"
      yamlKey="chat_permissions"
      htmlFor={id}
      help={
        <>
          What a new session may do without asking. Saved to factories.yml and used at once, with no restart.
          {pinned && " Until hq web starts again: its --chat-permissions flag sets the default at each start."}
          {error && (
            <span role="alert" className="mt-1 block text-destructive">
              {error}
            </span>
          )}
        </>
      }
    >
      <div className="sm:flex sm:justify-end">
        <PermissionSelect
          id={id}
          describedBy={`${id}-help`}
          value={value}
          onChange={change}
          disabled={busy}
          label="Default session permissions"
          testId="default-permission-select"
        />
      </div>
    </Setting>
  )
}

/** Opt-in browser desktop notifications when a session enters waiting in a background tab; localStorage only. */
function BrowserNotifications() {
  const id = React.useId()
  const { enabled, support, setEnabled } = useNotifications()
  const stateLabel =
    support === "unsupported" ? "Unavailable" : support === "denied" ? "Blocked" : enabled ? "On" : "Off"
  const help =
    support === "unsupported"
      ? "This browser does not support desktop notifications."
      : support === "denied"
        ? "This browser blocked notifications for this site. Allow notifications in browser site settings to turn this on."
        : "Show a desktop notification when a session enters waiting while this tab is hidden. Stored in this browser only, never in factories.yml."
  return (
    <Setting label="Browser notifications" htmlFor={id} help={help}>
      <div className="flex items-center gap-3 sm:justify-end">
        <span id={`${id}-state`} data-testid="notifications-state" className="text-xs text-muted-foreground">
          {stateLabel}
        </span>
        <Switch
          id={id}
          checked={enabled}
          aria-describedby={`${id}-help ${id}-state`}
          onCheckedChange={(checked) => void setEnabled(checked)}
          data-testid="notifications-switch"
        />
      </div>
    </Setting>
  )
}

/** T3 Code's sign-in: its state, and Sign in or Sign out without restarting hq web. Never shows a token. */
function T3SignIn({ auth, reload }: { auth: T3Auth; reload: () => void }) {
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
  return (
    <>
      <Setting
        label="T3 Code sign-in"
        help={
          <>
            {auth.source === "env"
              ? `The token comes from ${variable}, which overrides a sign-in.`
              : auth.signed_in
                ? <>The token is stored in <Path>{auth.file}</Path>.</>
                : "Sign in to let sessions run as T3 Code threads."}
            {error && (
              <span role="alert" className="mt-1 block text-destructive">
                {error}
              </span>
            )}
          </>
        }
      >
        <div className="flex flex-wrap items-center gap-3 sm:justify-end">
          <span className="text-xs text-muted-foreground" data-testid="t3-auth-state" role="status">
            {state}
          </span>
          {auth.source === "oauth" ? (
            <Button variant="outline" size="sm" data-testid="t3-sign-out" onClick={signOut} disabled={busy}>
              Sign out
            </Button>
          ) : (
            <Button size="sm" data-testid="t3-sign-in" onClick={signIn} disabled={busy}>
              Sign in
            </Button>
          )}
        </div>
      </Setting>
    </>
  )
}
