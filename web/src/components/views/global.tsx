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
import { Loaded, Page, useJSON } from "./page"

type SettingsData = {
  url: string
  allowed_hosts: string[]
  factories_file: string
  factories: { id: string; name: string; root: string; source: string; active: boolean }[]
  skipped: { entry: string; warning: string }[]
  brains: { file: string; brains: { name: string; path: string; valid: boolean }[]; warning: string | null }
  default_permissions: PermissionMode
  chat_backend: ChatBackend
  overrides: Record<string, string | null>
}

const SOURCE: Record<string, string> = {
  "--root": "The active factory: --root, $HQ_ROOT or the folder hq web started in",
  "--factory": "From a --factory flag",
  "factories.yml": "From factories.yml",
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
                      : "Sessions run as ACP sessions on this machine. Set --t3-url, $HQ_T3_URL or t3.url in factories.yml to run them in T3 Code."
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
                    Skipped <Path>{x.entry}</Path> from factories.yml: {x.warning}
                  </li>
                ))}
              </Group>

              <Group
                title="Host brains"
                help={
                  <>
                    The brains named under <code className="font-mono text-xs">brains:</code> in factories.yml, which a
                    factory's <code className="font-mono text-xs">upstream_brains</code> can list by name. Read fresh on
                    each load; edit the file to change them.
                  </>
                }
              >
                {s.brains.brains.map((b) => (
                  <li key={b.name} className="space-y-0.5 px-4 py-3" data-testid="host-brain">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm">{b.name}</span>
                      {b.valid ? (
                        <Badge variant="secondary">Brain checkout</Badge>
                      ) : (
                        <Badge variant="outline" className="border-amber-600/40 text-amber-700 dark:text-amber-400">
                          Not a brain checkout
                        </Badge>
                      )}
                    </div>
                    <p className="text-xs text-muted-foreground">
                      <Path>{b.path}</Path>
                    </p>
                    {!b.valid && (
                      <p className="text-xs text-amber-700 dark:text-amber-400">
                        No <code className="font-mono">raw/</code> folder there, so hq skips this brain.
                      </p>
                    )}
                  </li>
                ))}
                {s.brains.warning && (
                  <li role="alert" className="px-4 py-3 text-xs text-amber-700 dark:text-amber-400" data-testid="host-brains-warning">
                    Cannot read host brains: {s.brains.warning}
                  </li>
                )}
                {!s.brains.brains.length && !s.brains.warning && (
                  <li className="px-4 py-3 text-sm text-muted-foreground" data-testid="host-brains-empty">
                    No host brains: add <code className="font-mono text-xs">brains:</code> to{" "}
                    <Path>{s.brains.file}</Path> to name one.
                  </li>
                )}
              </Group>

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
                  help="Lists more factories, the default permissions and any T3 Code settings."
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
