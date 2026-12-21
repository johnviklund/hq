// Settings and Setup's edit forms for hq.yml and roster.yml. A save POSTs only the keys a form owns to
// /api/factories/<id>/config; the server runs `hq check all` on the result first and lands it as a local commit
// or a pull request, so git stays the only store and a failing check changes nothing.
import * as React from "react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Badge } from "@/components/ui/badge"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { cn } from "@/lib/utils"
import { ArrowRightIcon, CheckIcon, GitCommitHorizontalIcon, GitPullRequestIcon, PencilIcon, PlusIcon, Trash2Icon } from "lucide-react"
import { HqPolicyRows, type HqContext } from "./hq-panel"
import { ReadAt, RefreshButton, Warnings } from "./page"

/** A builder challenger in seats.build.pool: the trial gives it the jflow lane's effort, so it names none. */
export type PoolEntry = { harness?: string; model?: string; vendor?: string }
export type Seat = { role?: string; harness?: string; model?: string; vendor?: string; effort?: string; reason?: string; fallback?: Seat | null; pool?: PoolEntry[] }
export type Roles = Record<string, { job: string; steps: string[]; skill?: string | null }>
export type Harnesses = Record<string, { name?: string; models: Record<string, string[]> }>
export type Roster = {
  seats?: Record<string, Seat>
  repos?: Record<string, { seats: Record<string, Seat> }>
  different_vendors?: boolean
  other_vendor?: Seat
  tools?: string[]
  secrets?: string[]
}
type Edits = Partial<Record<"hq.yml" | "roster.yml", Record<string, unknown>>>
type Saved = { mode: "commit" | "pr"; files: string[]; commit: string; branch?: string | null; url?: string; warnings: string[] }

const UNSET = "__unset"
const EFFORTS = ["low", "medium", "high", "xhigh"]
const STEPS = ["spec", "build", "check", "done"]
const list = (text: string) =>
  text
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)

/** A labelled shadcn Select; `optional` adds an "unset" choice that maps to undefined. */
function Pick({ label, value, options, onChange, optional, testid }: {
  label: string
  value: string | undefined
  options: string[]
  onChange: (v: string | undefined) => void
  optional?: string
  testid?: string
}) {
  const all = value && !options.includes(value) ? [value, ...options] : options
  return (
    <label className="grid min-w-0 gap-1 text-xs text-muted-foreground">
      {label}
      <Select value={value ?? (optional ? UNSET : "")} onValueChange={(v) => onChange(v === UNSET ? undefined : v)}>
        <SelectTrigger size="sm" className="w-full min-w-0" aria-label={label} data-testid={testid}>
          <SelectValue placeholder="choose" />
        </SelectTrigger>
        <SelectContent>
          {optional && <SelectItem value={UNSET}>{optional}</SelectItem>}
          {all.map((o) => (
            <SelectItem key={o} value={o}>
              {o}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </label>
  )
}

function Field({ label, value, onChange, placeholder, testid, className }: {
  label: string
  value: string
  onChange: (v: string) => void
  placeholder?: string
  testid?: string
  className?: string
}) {
  return (
    <label className={`grid min-w-0 gap-1 text-xs text-muted-foreground ${className ?? ""}`}>
      {label}
      <Input aria-label={label} className="h-8 text-sm" value={value} placeholder={placeholder} data-testid={testid} onChange={(e) => onChange(e.target.value)} />
    </label>
  )
}

const bool = (v: unknown) => (v === true ? "true" : v === false ? "false" : undefined)
const unbool = (v?: string) => (v === undefined ? null : v === "true")

/** POST one save, keeping the server's list of `hq check` errors. A local commit reloads the view, which remounts
 * the form with what git now holds, so the caller keeps this state above the form and the result stays shown. */
export function useSave(factory: string, onSaved: () => void) {
  const [busy, setBusy] = React.useState<null | "commit" | "pr">(null)
  const [saved, setSaved] = React.useState<Saved | null>(null)
  const [failed, setFailed] = React.useState<{ error: string; errors: string[] } | null>(null)
  // Bumps on every save that lands. The form is keyed on it, so after a pull request opens its edits clear and
  // the rows stop reading Unsaved; the result alert, kept here above the form, still links the PR.
  const [round, setRound] = React.useState(0)
  const save = async (edits: Edits, mode: "commit" | "pr") => {
    setBusy(mode)
    setSaved(null)
    setFailed(null)
    try {
      const res = await fetch(`/api/factories/${factory}/config`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ edits, mode }),
      })
      const data = await res.json()
      if (!res.ok) setFailed({ error: data.error ?? `HTTP ${res.status}`, errors: data.errors ?? [] })
      else {
        setSaved(data as Saved)
        setRound((n) => n + 1)
        if (mode === "commit") onSaved()
      }
    } catch (e) {
      setFailed({ error: (e as Error).message, errors: [] })
    } finally {
      setBusy(null)
    }
  }
  return { busy, saved, failed, save, round }
}

/** The two ways to save, and what the last save did. */
export type SaveState = ReturnType<typeof useSave>

function SaveBar({ what, changed, state, edits }: { what: string; changed: boolean; state: SaveState; edits: () => Edits }) {
  const { busy, saved, failed, save } = state
  return (
    // `contents` lets the button row stick within the whole section, not within this wrapper.
    <div className="contents">
      <div
        data-testid="save-bar"
        className={cn(
          "flex flex-wrap items-center gap-2 rounded-lg border bg-muted/30 p-3",
          // While there is something to save, the buttons stay in view at the foot of their section.
          changed && "sticky bottom-3 z-10 bg-background shadow-[0_4px_16px_-4px_rgb(0_0_0/0.15)]",
        )}
      >
        <p className="mr-auto text-xs text-muted-foreground">
          {failed ? (
            <span className="text-destructive">Nothing was saved; the reason is below the form.</span>
          ) : (
            <>
              {changed ? `Unsaved changes to ${what}.` : `No changes to ${what}.`} hq check all runs before anything is
              written.
            </>
          )}
        </p>
        <Button size="sm" disabled={!changed || busy !== null} onClick={() => save(edits(), "commit")} data-testid="save-commit">
          <GitCommitHorizontalIcon /> {busy === "commit" ? "Checking…" : "Save as commit"}
        </Button>
        <Button size="sm" variant="outline" disabled={!changed || busy !== null} onClick={() => save(edits(), "pr")} data-testid="save-pr">
          <GitPullRequestIcon /> {busy === "pr" ? "Checking…" : "Open pull request"}
        </Button>
      </div>
      <div className="mt-3 space-y-3 empty:hidden">
      {failed && <Warnings title={failed.errors.length ? failed.error : "Nothing was saved"} items={failed.errors.length ? failed.errors : [failed.error]} />}
      {saved && (
        <Alert data-testid="save-result">
          <CheckIcon />
          <AlertTitle>
            {saved.mode === "commit" ? (
              <>
                Committed {saved.commit.slice(0, 7)} on {saved.branch ?? "a detached HEAD"}, not pushed
              </>
            ) : (
              <>
                Opened{" "}
                <a className="underline" href={saved.url} target="_blank" rel="noreferrer">
                  {saved.url}
                </a>
              </>
            )}
          </AlertTitle>
          <AlertDescription>
            <p>Changed {saved.files.join(", ")}.</p>
            {saved.warnings.map((w) => (
              <p key={w}>{w}</p>
            ))}
          </AlertDescription>
        </Alert>
      )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- Settings: hq.yml switches and repos

const TEXT_SWITCHES = ["name", "gate_label", "gate_column"] as const
const BOOL_SWITCHES = ["jev", "hosted_agents"] as const
const WAKE_INT_FIELDS = [
  { key: "lease_minutes", label: "Lease minutes", help: "How long a wake lease holds an active issue before reclaim." },
  { key: "max_active", label: "Max active", help: "Maximum concurrent active leases across this factory." },
  { key: "max_reclaims", label: "Max reclaims", help: "Reclaim attempts before wake escalates an issue." },
  { key: "missed_after_minutes", label: "Missed after minutes", help: "Minutes without a wake before heartbeat turns overdue." },
  { key: "max_consecutive_failures", label: "Max consecutive failures", help: "Failed wakes in a row before wake pauses itself." },
] as const
type WakeIntKey = (typeof WAKE_INT_FIELDS)[number]["key"]

export type DreamRoleConfig = { harness?: string; model?: string; effort?: string }
export type DreamConfig = {
  values: { writer?: DreamRoleConfig; pruner?: DreamRoleConfig }
  harnesses: string[]
  efforts: string[]
}
const DREAM_ROLES = [
  { key: "writer" as const, label: "Writer", help: "Analyzer model that drafts candidates from new sessions and records." },
  { key: "pruner" as const, label: "Pruner", help: "Pruner model that merges, filters and checks candidates." },
]

export type WakeConfig = {
  values: Record<string, unknown>
  defaults: {
    enabled: boolean
    lease_minutes: number
    max_active: number
    max_reclaims: number
    missed_after_minutes: number
    max_consecutive_failures: number
  }
}
export type WakeLease = {
  repo: string
  number: number
  title?: string
  holder?: string | null
  expires_at?: string | null
  reclaims: number
  expired: boolean
  locked: boolean
}
export type WakeFollowup = {
  repo: string
  number: number
  title?: string
  state: string
  due_at?: string | null
  due: boolean
  reason?: string
  issue_state?: string | null
}
export type WakeStatus = {
  enabled: boolean
  heartbeat: {
    repo?: string | null
    issue_number?: number | null
    last_wake_at?: string | null
    age_minutes?: number | null
    consecutive_failures: number
    paused?: boolean
    overdue?: boolean
    status: string
    error?: string | null
  }
  leases: WakeLease[]
  followups: WakeFollowup[]
  errors: string[]
}

export type EffectiveRuleResult = {
  allowed: boolean
  source: string
  layers: { org: boolean | null; factory: boolean; repo: boolean | null; run_ceiling: boolean | null }
}
export type RepoRuleMap = Record<string, Partial<Record<"jev" | "hosted_agents", boolean>>>
export type RepoReviewSuite = { name: string; command?: string | string[] }
export type RepoReviewEntry = {
  exact_head?: boolean
  bookkeeping_paths?: string[]
  required_suites?: RepoReviewSuite[]
  required_checks?: string[]
  after_draft_checks?: string[]
  board?: string
}
export type RepoReviewMap = Record<string, RepoReviewEntry>
export type DataRulesSummary = {
  effective: Partial<Record<"jev" | "hosted_agents", EffectiveRuleResult>>
  repo_rules: RepoRuleMap
  repos: {
    repo: string
    effective: Partial<Record<"jev" | "hosted_agents", EffectiveRuleResult>>
    overrides: Partial<Record<"jev" | "hosted_agents", boolean>>
  }[]
  conductor: { supports_policy: boolean | null }
  unsupported_restrictions: { capability: string; flag: string | null; reason: string }[]
  warnings: string[]
}

/** The scalar hq.yml keys Settings edits; list, map, and uneditable keys are never returned here. */
export type SettingsSwitches = {
  name?: string
  gate_label?: string
  gate_column?: string
  jev?: boolean
  hosted_agents?: boolean
  brain?: string | null
}
/** A connected repo and where hq found its checkout. */
export type RepoCheckout = { repo: string; checkout: string | null; error: string | null }
/** Where the factory's own brain resolves. */
export type Knowledge = {
  own: { path: string | null; source: string | null; missing: string | null }
}
/** The factory's hq.yml `hq`, the HQ that applies on this host, read-only, and each HQ rule the factory breaks. */
export type FactoryHq = { declared: string | null; hq: HqContext | null; violations: string[]; warning: string | null }
/** One hq.yml `people` pair, and the factory brain's wiki/people/<handle>.md for it when it exists. */
export type Person = { login: string; handle: string; pages: { layer: string; path: string }[] }

/** One setting: its plain name, the key it writes, what it does, then its control or value; `stack` puts a long
 * value under its help instead of beside it. */
export function Setting({ label, yamlKey, help, changed, htmlFor, stack, children }: {
  label: string
  yamlKey?: string
  help: React.ReactNode
  changed?: boolean
  htmlFor?: string
  stack?: boolean
  children: React.ReactNode
}) {
  return (
    <li
      className={cn(
        "grid gap-x-6 gap-y-2 px-4 py-3",
        !stack && "sm:grid-cols-[minmax(0,1fr)_minmax(0,16rem)] sm:items-center",
      )}
    >
      <div className="min-w-0 space-y-0.5">
        <div className="flex flex-wrap items-center gap-2">
          <Label htmlFor={htmlFor} className="text-sm font-medium">
            {label}
          </Label>
          {yamlKey && <code className="font-mono text-[11px] text-muted-foreground">{yamlKey}</code>}
          {changed && <Unsaved id={htmlFor && `${htmlFor}-unsaved`} />}
        </div>
        <p id={htmlFor && `${htmlFor}-help`} className="text-xs text-muted-foreground">
          {help}
        </p>
      </div>
      <div className="min-w-0">{children}</div>
    </li>
  )
}

export function Group({ title, help, children }: { title: string; help?: React.ReactNode; children: React.ReactNode }) {
  const id = React.useId()
  return (
    <section className="space-y-2" aria-labelledby={id}>
      <div className="space-y-0.5">
        <h2 id={id} className="text-base font-semibold">
          {title}
        </h2>
        {help && <p className="text-sm text-muted-foreground">{help}</p>}
      </div>
      <ul className="divide-y rounded-lg border">{children}</ul>
    </section>
  )
}

/** On, off, or off because hq.yml does not set it: hq reads each of these as on only for `true`. Switching an unset
 * setting on and off again leaves it unset, so undoing writes nothing. */
function Toggle({ id, value, initial, onChange, describedBy, testid }: {
  id: string
  value: string | undefined
  initial: string | undefined
  onChange: (v: string | undefined) => void
  describedBy: string
  testid: string
}) {
  const on = value === "true"
  return (
    <div className="flex items-center gap-3 sm:justify-end">
      <span id={`${id}-state`} className="text-xs text-muted-foreground">
        {on ? "On" : value === "false" ? "Off" : "Off, not set"}
      </span>
      <Switch
        id={id}
        checked={on}
        aria-describedby={`${describedBy} ${id}-state`}
        onCheckedChange={(c) => onChange(c ? "true" : initial === undefined ? undefined : "false")}
        data-testid={testid}
      />
    </div>
  )
}

function formatWakeTime(iso?: string | null): string {
  if (!iso) return "Never"
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
}

function WakeStatusCard({
  status,
  readAt,
  refreshing,
  onRefresh,
}: {
  status: WakeStatus
  readAt?: string | null
  refreshing: boolean
  onRefresh: () => void
}) {
  const hb = status.heartbeat
  const badgeVariant =
    hb.status === "healthy"
      ? "secondary"
      : hb.status === "paused" || hb.status === "overdue" || hb.status === "unreadable"
        ? "destructive"
        : "outline"
  return (
    <aside className="space-y-3 rounded-lg border bg-muted/20 p-4" data-testid="wake-status" aria-label="Live wake status">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Live wake status</h3>
        <Badge variant={badgeVariant} data-testid="wake-heartbeat-badge">
          {hb.status ? hb.status[0].toUpperCase() + hb.status.slice(1) : hb.status}
        </Badge>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <ReadAt at={readAt} />
        <RefreshButton loading={refreshing} onClick={onRefresh} />
      </div>
      <dl className="space-y-2 text-xs">
        <div className="flex items-baseline justify-between gap-2">
          <dt className="text-muted-foreground">Heartbeat</dt>
          <dd className="text-right font-medium">
            {hb.repo && hb.issue_number ? (
              <a
                href={`https://github.com/${hb.repo}/issues/${hb.issue_number}`}
                target="_blank"
                rel="noopener noreferrer"
                className="font-mono underline-offset-4 hover:underline"
              >
                {hb.repo.split("/").pop()}#{hb.issue_number}
              </a>
            ) : (
              <span className="capitalize">{hb.status}</span>
            )}
          </dd>
        </div>
        <div className="flex items-baseline justify-between gap-2">
          <dt className="text-muted-foreground">Last wake</dt>
          <dd className="text-right tabular-nums" title={hb.last_wake_at ?? undefined} data-testid="wake-last-wake">
            {formatWakeTime(hb.last_wake_at)}
          </dd>
        </div>
        <div className="flex items-baseline justify-between gap-2">
          <dt className="text-muted-foreground">Consecutive failures</dt>
          <dd className="text-right font-medium tabular-nums" data-testid="wake-failures">
            {hb.consecutive_failures ?? 0}
          </dd>
        </div>
        <div className="space-y-1 border-t pt-2">
          <div className="flex items-baseline justify-between gap-2">
            <dt className="text-muted-foreground">Active leases</dt>
            <dd className="font-medium tabular-nums" data-testid="wake-leases-count">
              {status.leases.length}
            </dd>
          </div>
          {status.leases.length > 0 && (
            <ul className="space-y-1">
              {status.leases.map((l) => (
                <li key={`${l.repo}#${l.number}`} className="flex flex-wrap items-center justify-between gap-1 text-[11px]" data-testid="wake-lease">
                  <a
                    href={`https://github.com/${l.repo}/issues/${l.number}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="font-mono underline-offset-4 hover:underline"
                  >
                    {l.repo.split("/").pop()}#{l.number}
                  </a>
                  <span className="text-muted-foreground">
                    {l.expired ? "expired" : "active"}
                    {l.reclaims > 0 ? ` · ${l.reclaims} reclaims` : ""}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="space-y-1 border-t pt-2">
          <div className="flex items-baseline justify-between gap-2">
            <dt className="text-muted-foreground">Pending follow-ups</dt>
            <dd className="font-medium tabular-nums" data-testid="wake-followups-count">
              {status.followups.length}
            </dd>
          </div>
          {status.followups.length > 0 && (
            <ul className="space-y-1">
              {status.followups.map((fu) => (
                <li key={`${fu.repo}#${fu.number}`} className="space-y-0.5 text-[11px]" data-testid="wake-followup">
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <a
                      href={`https://github.com/${fu.repo}/issues/${fu.number}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-mono underline-offset-4 hover:underline"
                    >
                      {fu.repo.split("/").pop()}#{fu.number}
                    </a>
                    <span className="text-muted-foreground">{fu.due ? "due" : "pending"}</span>
                  </div>
                  {fu.reason && <p className="truncate text-muted-foreground" title={fu.reason}>{fu.reason}</p>}
                </li>
              ))}
            </ul>
          )}
        </div>
      </dl>
      {status.errors.length > 0 && <Warnings title="Could not read live wake status" items={status.errors} />}
    </aside>
  )
}

/** hq.yml's switches and repos in plain-language groups, always editable, with one save bar for the file. */
export function SettingsForm({ switches, repos, repoRules, repoReview, dataRules, hq, owners, people, knowledge, dream, wake, wakeStatus, wakeReadAt, refreshing, onRefresh, state }: {
  switches: SettingsSwitches
  repos: RepoCheckout[]
  repoRules?: RepoRuleMap
  repoReview?: RepoReviewMap
  dataRules?: DataRulesSummary
  hq: FactoryHq
  owners: string[]
  people: Person[]
  knowledge: Knowledge
  dream?: DreamConfig
  wake: WakeConfig
  wakeStatus: WakeStatus
  wakeReadAt?: string | null
  refreshing: boolean
  onRefresh: () => void
  state: SaveState
}) {
  const dreamValues = dream?.values ?? {}
  const dreamHarnesses = dream?.harnesses ?? ["claude", "codex", "agy", "copilot"]
  const dreamEfforts = dream?.efforts ?? ["low", "medium", "high", "xhigh", "max"]
  const savedRepoRules = React.useMemo(() => repoRules ?? dataRules?.repo_rules ?? {}, [repoRules, dataRules?.repo_rules])
  const savedRepoReview = React.useMemo(() => repoReview ?? {}, [repoReview])
  const formatSuites = (suites?: RepoReviewSuite[]) =>
    (suites ?? [])
      .map((s) => {
        if (s.command === undefined) return s.name
        const cmd = Array.isArray(s.command) ? s.command.join(" ") : s.command
        return `${s.name}=${cmd}`
      })
      .join(", ")
  const initial = React.useMemo(
    () => ({
      values: {
        ...Object.fromEntries(TEXT_SWITCHES.map((k) => [k, String(switches[k] ?? "")])),
        ...Object.fromEntries(BOOL_SWITCHES.map((k) => [k, bool(switches[k])])),
        brain: switches.brain === undefined || switches.brain === null ? "" : String(switches.brain),
        hq: hq.declared ?? "",
      } as Record<string, string | undefined>,
      repoRules: Object.fromEntries(
        Object.entries(savedRepoRules).map(([r, entry]) => [
          r,
          {
            jev: entry.jev === false ? "false" : entry.jev === true ? "true" : "",
            hosted_agents: entry.hosted_agents === false ? "false" : entry.hosted_agents === true ? "true" : "",
          },
        ]),
      ) as Record<string, { jev: string; hosted_agents: string }>,
      repoReview: Object.fromEntries(
        Object.entries(savedRepoReview).map(([r, entry]) => [
          r,
          {
            exact_head: entry.exact_head === true ? "true" : entry.exact_head === false ? "false" : "",
            bookkeeping_paths: (entry.bookkeeping_paths ?? []).join(", "),
            required_suites: formatSuites(entry.required_suites),
            required_checks: (entry.required_checks ?? []).join(", "),
            after_draft_checks: (entry.after_draft_checks ?? []).join(", "),
            board: entry.board ?? "",
          },
        ]),
      ) as Record<
        string,
        {
          exact_head: string
          bookkeeping_paths: string
          required_suites: string
          required_checks: string
          after_draft_checks: string
          board: string
        }
      >,
      dream: {
        writer: {
          harness: dreamValues.writer?.harness ?? "",
          model: dreamValues.writer?.model ?? "",
          effort: dreamValues.writer?.effort ?? "",
        },
        pruner: {
          harness: dreamValues.pruner?.harness ?? "",
          model: dreamValues.pruner?.model ?? "",
          effort: dreamValues.pruner?.effort ?? "",
        },
      },
      wakeEnabled: bool(wake.values.enabled),
      wakeInts: Object.fromEntries(
        WAKE_INT_FIELDS.map(({ key }) => [
          key,
          wake.values[key] === undefined || wake.values[key] === null ? "" : String(wake.values[key]),
        ]),
      ) as Record<WakeIntKey, string>,
      repos: repos.map((r) => r.repo),
      owners,
      people: people.map((p) => [p.login, p.handle] as [string, string]),
    }),
    [switches, repos, savedRepoRules, savedRepoReview, hq.declared, owners, people, dreamValues, wake],
  )
  const [form, setForm] = React.useState(initial)
  const [adding, setAdding] = React.useState("")
  const [addingOwner, setAddingOwner] = React.useState("")
  const [addingLogin, setAddingLogin] = React.useState("")
  const [addingHandle, setAddingHandle] = React.useState("")
  const ids = React.useId()
  const v = form.values
  const set = (k: string, value: string | undefined) => setForm((f) => ({ ...f, values: { ...f.values, [k]: value } }))
  const setRepoRule = (repo: string, rule: "jev" | "hosted_agents", value: string) =>
    setForm((f) => {
      const prev = f.repoRules[repo] ?? { jev: "", hosted_agents: "" }
      const next = { ...prev, [rule]: value }
      const updated = { ...f.repoRules }
      if (!next.jev && !next.hosted_agents) delete updated[repo]
      else updated[repo] = next
      return { ...f, repoRules: updated }
    })
  const setRepoReviewField = (
    repo: string,
    field: "exact_head" | "bookkeeping_paths" | "required_suites" | "required_checks" | "after_draft_checks" | "board",
    value: string,
  ) =>
    setForm((f) => {
      const prev = f.repoReview[repo] ?? {
        exact_head: "",
        bookkeeping_paths: "",
        required_suites: "",
        required_checks: "",
        after_draft_checks: "",
        board: "",
      }
      const next = { ...prev, [field]: value }
      const updated = { ...f.repoReview }
      if (Object.values(next).every((x) => !x.trim())) delete updated[repo]
      else updated[repo] = next
      return { ...f, repoReview: updated }
    })
  const setWakeEnabled = (value: string | undefined) => setForm((f) => ({ ...f, wakeEnabled: value }))
  const setDream = (role: "writer" | "pruner", field: "harness" | "model" | "effort", value: string) =>
    setForm((f) => ({ ...f, dream: { ...f.dream, [role]: { ...f.dream[role], [field]: value } } }))
  const setWakeInt = (k: WakeIntKey, value: string) =>
    setForm((f) => ({ ...f, wakeInts: { ...f.wakeInts, [k]: value } }))
  const setRepos = (r: string[]) => setForm((f) => ({ ...f, repos: r }))
  const setOwners = (o: string[]) => setForm((f) => ({ ...f, owners: o }))
  const setPeople = (p: [string, string][]) => setForm((f) => ({ ...f, people: p }))
  const edits = (): Edits => {
    const wakeMap: Record<string, unknown> = {}
    if (form.wakeEnabled !== undefined) wakeMap.enabled = form.wakeEnabled === "true"
    for (const { key } of WAKE_INT_FIELDS) {
      const raw = form.wakeInts[key].trim()
      if (raw !== "") wakeMap[key] = /^-?\d+$/.test(raw) ? Number.parseInt(raw, 10) : raw
    }
    const dreamMap: Record<string, Record<string, string>> = {}
    for (const { key: role } of DREAM_ROLES) {
      const entry: Record<string, string> = {}
      const r = form.dream[role]
      if (r.harness.trim()) entry.harness = r.harness.trim()
      if (r.model.trim()) entry.model = r.model.trim()
      if (r.effort.trim()) entry.effort = r.effort.trim()
      if (Object.keys(entry).length) dreamMap[role] = entry
    }
    const repoRulesMap: Record<string, Record<string, boolean>> = {}
    for (const repo of form.repos) {
      const entry = form.repoRules[repo]
      if (!entry) continue
      const built: Record<string, boolean> = {}
      if (entry.jev === "false") built.jev = false
      else if (entry.jev === "true") built.jev = true
      if (entry.hosted_agents === "false") built.hosted_agents = false
      else if (entry.hosted_agents === "true") built.hosted_agents = true
      if (Object.keys(built).length) repoRulesMap[repo] = built
    }
    const repoReviewMap: Record<string, Record<string, unknown>> = {}
    for (const repo of form.repos) {
      const entry = form.repoReview[repo]
      if (!entry) continue
      const built: Record<string, unknown> = {}
      if (entry.exact_head === "true") built.exact_head = true
      else if (entry.exact_head === "false") built.exact_head = false
      const bp = list(entry.bookkeeping_paths)
      if (bp.length) built.bookkeeping_paths = bp
      const suites = list(entry.required_suites).map((tok) => {
        const eq = tok.indexOf("=")
        if (eq > 0) return { name: tok.slice(0, eq).trim(), command: tok.slice(eq + 1).trim() }
        return { name: tok }
      })
      if (suites.length) built.required_suites = suites
      const reqChecks = list(entry.required_checks)
      if (reqChecks.length) built.required_checks = reqChecks
      const afterDraft = list(entry.after_draft_checks)
      if (afterDraft.length) built.after_draft_checks = afterDraft
      if (entry.board.trim()) built.board = entry.board.trim()
      if (Object.keys(built).length) repoReviewMap[repo] = built
    }
    return {
      "hq.yml": {
        ...Object.fromEntries(TEXT_SWITCHES.map((k) => [k, v[k] ?? ""])),
        ...Object.fromEntries(BOOL_SWITCHES.map((k) => [k, unbool(v[k])])),
        repo_rules: Object.keys(repoRulesMap).length ? repoRulesMap : null,
        repo_review: Object.keys(repoReviewMap).length ? repoReviewMap : null,
        brain: v.brain?.trim() ? v.brain.trim() : null,
        repos: form.repos,
        hq: v.hq?.trim() ? v.hq.trim() : null,
        owners: form.owners.length ? form.owners : null,
        people: form.people.length ? Object.fromEntries(form.people) : null,
        dream: Object.keys(dreamMap).length ? dreamMap : null,
        wake: Object.keys(wakeMap).length ? wakeMap : null,
      },
    }
  }
  const changed = JSON.stringify(form) !== JSON.stringify(initial)
  const dirty = (k: string) => v[k] !== initial.values[k]
  // A control's description: its help line, and Unsaved while it differs from the file.
  const described = (k: string) => [`${ids}-${k}-help`, dirty(k) && `${ids}-${k}-unsaved`].filter(Boolean).join(" ")
  const toggle = (k: (typeof BOOL_SWITCHES)[number]) => (
    <Toggle
      id={`${ids}-${k}`}
      value={v[k]}
      initial={initial.values[k]}
      onChange={(x) => set(k, x)}
      describedBy={described(k)}
      testid={`switch-${k}`}
    />
  )
  const found = new Map(repos.map((r) => [r.repo, r]))
  const removed = initial.repos.filter((r) => !form.repos.includes(r))
  const add = () => {
    const name = adding.trim()
    if (name && !form.repos.includes(name)) setRepos([...form.repos, name])
    setAdding("")
  }
  const removedOwners = initial.owners.filter((o) => !form.owners.includes(o))
  const addOwner = () => {
    const login = addingOwner.trim()
    if (login && !form.owners.includes(login)) setOwners([...form.owners, login])
    setAddingOwner("")
  }
  const saved = new Map(people.map((p) => [p.login, p]))
  const logins = form.people.map(([l]) => l)
  const removedPeople = initial.people.filter(([l]) => !logins.includes(l)).map(([l]) => l)
  const addPerson = () => {
    const login = addingLogin.trim()
    const handle = addingHandle.trim()
    if (!login || !handle || logins.includes(login)) return
    setPeople([...form.people, [login, handle]])
    setAddingLogin("")
    setAddingHandle("")
  }
  const own = knowledge.own
  const text = (k: (typeof TEXT_SWITCHES)[number] | "brain" | "hq", placeholder?: string) => (
    <Input
      id={`${ids}-${k}`}
      className="h-8 text-sm"
      value={v[k] ?? ""}
      placeholder={placeholder}
      aria-describedby={described(k)}
      data-testid={`switch-${k}`}
      onChange={(e) => set(k, e.target.value)}
    />
  )
  return (
    <div className="space-y-8" data-testid="settings-form">
      <Group title="Factory">
        <Setting label="Name" yamlKey="name" help="What hq web and the hq CLI call this factory." changed={dirty("name")} htmlFor={`${ids}-name`}>
          {text("name")}
        </Setting>
      </Group>

      <Group
        title="Repos"
        help={
          <>
            The repos this factory connects, as owner/name. hq never clones: a checkout is the folder mapped in{" "}
            <code className="font-mono text-xs">.hq/repos.yml</code>, else one beside this factory.
          </>
        }
      >
        {form.repos.map((r) => {
          const at = found.get(r)
          return (
            <li key={r} className="flex items-start gap-3 px-4 py-3" data-testid="repo">
              <div className="min-w-0 flex-1 space-y-0.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-sm">{r}</span>
                  {!initial.repos.includes(r) && <Unsaved />}
                </div>
                {at?.checkout ? (
                  <p className="truncate font-mono text-xs text-muted-foreground" title={at.checkout}>
                    {at.checkout}
                  </p>
                ) : at ? (
                  <p className="text-xs text-amber-700 dark:text-amber-400">No local checkout: {at.error ?? "not found"}</p>
                ) : (
                  <p className="text-xs text-muted-foreground">hq looks for its checkout once this is saved.</p>
                )}
              </div>
              <Button
                variant="ghost"
                size="icon"
                className="-my-1 size-8 shrink-0 text-muted-foreground"
                aria-label={`Remove ${r}`}
                onClick={() => setRepos(form.repos.filter((x) => x !== r))}
              >
                <Trash2Icon />
              </Button>
            </li>
          )
        })}
        {!form.repos.length && <li className="px-4 py-3 text-sm text-muted-foreground">No repos connected.</li>}
        {!!removed.length && (
          <li className="px-4 py-3 text-xs text-amber-700 dark:text-amber-400" data-testid="repos-removed">
            Unsaved: removes {removed.join(", ")}.
          </li>
        )}
        <li className="px-4 py-3">
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              add()
            }}
          >
            <Input
              aria-label="Repo to connect"
              placeholder="owner/name"
              className="h-8 min-w-0 flex-1 text-sm sm:max-w-xs"
              value={adding}
              onChange={(e) => setAdding(e.target.value)}
            />
            <Button type="submit" size="sm" variant="outline" disabled={!adding.trim() || form.repos.includes(adding.trim())}>
              <PlusIcon /> Add repo
            </Button>
          </form>
        </li>
      </Group>

      <Group title="Escalation" help="How an issue that needs a person reaches one.">
        <Setting
          label="Label"
          yamlKey="gate_label"
          help="The GitHub label that hands an issue to a person."
          changed={dirty("gate_label")}
          htmlFor={`${ids}-gate_label`}
        >
          {text("gate_label")}
        </Setting>
        <Setting
          label="Board column"
          yamlKey="gate_column"
          help="Where those issues sit on the GitHub project board; the project needs a Status option of this name."
          changed={dirty("gate_column")}
          htmlFor={`${ids}-gate_column`}
        >
          {text("gate_column")}
        </Setting>
      </Group>

      <Group title="What may leave this machine" help="Both start off in a new hq.yml and are enforced before every launch, chat, improve, and dream call.">
        <Setting
          label="Jev"
          yamlKey="jev"
          help={
            <>
              Controls whether <code className="font-mono">hq route --suggest</code> and Conductor may call Jev, a
              hosted decision model. Off, Jev requests are blocked.
            </>
          }
          changed={dirty("jev")}
          htmlFor={`${ids}-jev`}
        >
          {toggle("jev")}
        </Setting>
        <Setting
          label="Hosted agents"
          yamlKey="hosted_agents"
          help="Controls whether runs, chats, improve, and dream may use hosted agents. Off, only verified local loopback routes may run."
          changed={dirty("hosted_agents")}
          htmlFor={`${ids}-hosted_agents`}
        >
          {toggle("hosted_agents")}
        </Setting>
        {dataRules && (
          <li className="space-y-2 px-4 py-3" data-testid="effective-data-rules">
            <p className="text-sm font-medium">Effective data policy</p>
            <div className="flex flex-wrap gap-3 text-xs">
              {(["jev", "hosted_agents"] as const).map((key) => {
                const info = dataRules.effective[key]
                if (!info) return null
                return (
                  <div
                    key={key}
                    className="flex flex-wrap items-center gap-1.5 rounded-md border bg-muted/30 px-2.5 py-1"
                    data-testid={`effective-rule-${key}`}
                  >
                    <code className="font-mono text-[11px]">{key}</code>
                    <span className={cn("font-medium", info.allowed ? "text-emerald-700 dark:text-emerald-400" : "text-amber-700 dark:text-amber-400")}>
                      {info.allowed ? "Allowed" : "Blocked"}
                    </span>
                    <span className="text-muted-foreground">({info.source})</span>
                  </div>
                )
              })}
            </div>
            {(dataRules.unsupported_restrictions.length > 0 || dataRules.warnings.length > 0) && (
              <div className="space-y-1 pt-1" role="alert" data-testid="data-rules-unsupported">
                {dataRules.warnings.map((w) => (
                  <p key={w} className="text-xs text-amber-700 dark:text-amber-400">
                    {w}
                  </p>
                ))}
                {dataRules.unsupported_restrictions
                  .filter((u) => !dataRules.warnings.some((w) => w.includes(u.reason)))
                  .map((u) => (
                    <p key={`${u.capability}:${u.reason}`} className="text-xs text-amber-700 dark:text-amber-400">
                      Host capability ({u.flag ?? u.capability}): {u.reason}
                    </p>
                  ))}
              </div>
            )}
          </li>
        )}
        <li className="space-y-3 px-4 py-3" data-testid="repo-rules">
          <div className="space-y-0.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">Per-repo policy</span>
              <code className="font-mono text-[11px] text-muted-foreground">repo_rules</code>
            </div>
            <p className="text-xs text-muted-foreground">
              Tighten <code className="font-mono">jev</code> or <code className="font-mono">hosted_agents</code> for
              individual connected repos. Repos inherit org and factory policy and can only tighten it.
            </p>
          </div>
          {form.repos.length === 0 ? (
            <p className="text-xs text-muted-foreground">Connect a repo to set per-repo overrides.</p>
          ) : (
            <ul className="divide-y rounded-md border">
              {form.repos.map((repoName) => {
                const eff = dataRules?.repos.find((x) => x.repo === repoName)?.effective
                const cur = form.repoRules[repoName] ?? { jev: "", hosted_agents: "" }
                const orig = initial.repoRules[repoName] ?? { jev: "", hosted_agents: "" }
                const repoDirty = cur.jev !== orig.jev || cur.hosted_agents !== orig.hosted_agents
                return (
                  <li
                    key={repoName}
                    className="flex flex-col gap-2 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between"
                    data-testid={`repo-rule-${repoName}`}
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs font-medium">{repoName}</span>
                        {repoDirty && <Unsaved />}
                      </div>
                      {eff && (
                        <p className="text-xs text-muted-foreground">
                          Jev: {eff.jev?.allowed ? "Allowed" : "Blocked"} ({eff.jev?.source ?? "inherited"}) · Hosted
                          agents: {eff.hosted_agents?.allowed ? "Allowed" : "Blocked"} (
                          {eff.hosted_agents?.source ?? "inherited"})
                        </p>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {(["jev", "hosted_agents"] as const).map((ruleKey) => (
                        <label key={ruleKey} className="flex items-center gap-1.5 text-xs">
                          <span className="font-mono text-[11px] text-muted-foreground">{ruleKey}</span>
                          <select
                            aria-label={`${repoName} ${ruleKey} rule`}
                            className="h-7 rounded-md border bg-background px-2 text-xs"
                            value={cur[ruleKey]}
                            onChange={(e) => setRepoRule(repoName, ruleKey, e.target.value)}
                            data-testid={`repo-rule-select-${repoName}-${ruleKey}`}
                          >
                            <option value="">Inherit</option>
                            <option value="false">Blocked (false)</option>
                          </select>
                        </label>
                      ))}
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </li>
      </Group>

      <Group
        title="Review policy"
        help={
          <>
            Per-repo review-state checks in <code className="font-mono text-xs">hq.yml</code>{" "}
            <code className="font-mono text-xs">repo_review</code>: exact-head enforcement, required suites, CI checks,
            post-draft checks and ProjectV2 board alignment.
          </>
        }
      >
        {form.repos.length === 0 ? (
          <li className="px-4 py-3 text-sm text-muted-foreground">Connect a repo to configure per-repo review policy.</li>
        ) : (
          form.repos.map((repoName) => {
            const empty = {
              exact_head: "",
              bookkeeping_paths: "",
              required_suites: "",
              required_checks: "",
              after_draft_checks: "",
              board: "",
            }
            const cur = form.repoReview[repoName] ?? empty
            const orig = initial.repoReview[repoName] ?? empty
            const rrDirty = JSON.stringify(cur) !== JSON.stringify(orig)
            return (
              <li key={repoName} className="space-y-3 px-4 py-3" data-testid={`repo-review-${repoName}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-medium">{repoName}</span>
                  <code className="font-mono text-[11px] text-muted-foreground">repo_review</code>
                  {rrDirty && <Unsaved />}
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <label className="grid gap-1 text-xs text-muted-foreground">
                    Exact head
                    <select
                      aria-label={`${repoName} exact_head`}
                      data-testid={`repo-review-exact-head-${repoName}`}
                      className="h-8 rounded-md border bg-background px-2 text-sm text-foreground"
                      value={cur.exact_head}
                      onChange={(e) => setRepoReviewField(repoName, "exact_head", e.target.value)}
                    >
                      <option value="">Inherit done_policy</option>
                      <option value="true">True (require exact head)</option>
                      <option value="false">False</option>
                    </select>
                  </label>
                  <Field
                    label="Board (OWNER/NUMBER)"
                    value={cur.board}
                    placeholder="owner/3"
                    testid={`repo-review-board-${repoName}`}
                    onChange={(val) => setRepoReviewField(repoName, "board", val)}
                  />
                  <Field
                    label="Required checks (comma-separated)"
                    value={cur.required_checks}
                    placeholder="ci, lint"
                    testid={`repo-review-required-checks-${repoName}`}
                    onChange={(val) => setRepoReviewField(repoName, "required_checks", val)}
                  />
                  <Field
                    label="After-draft checks (comma-separated)"
                    value={cur.after_draft_checks}
                    placeholder="deploy-preview, e2e"
                    testid={`repo-review-after-draft-checks-${repoName}`}
                    onChange={(val) => setRepoReviewField(repoName, "after_draft_checks", val)}
                  />
                  <Field
                    label="Required suites (name or name=cmd)"
                    value={cur.required_suites}
                    placeholder="unit=pytest -q"
                    testid={`repo-review-required-suites-${repoName}`}
                    onChange={(val) => setRepoReviewField(repoName, "required_suites", val)}
                  />
                  <Field
                    label="Bookkeeping paths (when exact_head is false)"
                    value={cur.bookkeeping_paths}
                    placeholder="WORKLOG.md"
                    testid={`repo-review-bookkeeping-paths-${repoName}`}
                    onChange={(val) => setRepoReviewField(repoName, "bookkeeping_paths", val)}
                  />
                </div>
              </li>
            )
          })
        )}
      </Group>

      <Group title="Knowledge base" help="Where hq brain searches research, lessons and decisions for this factory.">
        <Setting
          label="Brain folder"
          yamlKey="brain"
          help="The factory's own brain, a folder or submodule inside this factory's repo. Empty: hq.yml sets none."
          changed={dirty("brain")}
          htmlFor={`${ids}-brain`}
        >
          {text("brain", "Not set")}
        </Setting>
        <li className="space-y-0.5 px-4 py-3" data-testid="own-brain">
          <p className="text-sm font-medium">Brain in use</p>
          {own.path ? (
            <>
              <p className="truncate font-mono text-xs text-muted-foreground" title={own.path}>
                {own.path}
              </p>
              <p className="text-xs text-muted-foreground">
                Found through <code className="font-mono">{own.source}</code>, as saved.
              </p>
            </>
          ) : (
            <p className="text-xs text-amber-700 dark:text-amber-400">{own.missing}</p>
          )}
        </li>
      </Group>

      <Group
        title="HQ"
        help={
          <>
            The organization this factory belongs to. Its <code className="font-mono text-xs">org.yml</code> sets
            rules this factory cannot loosen; hq web shows them and never edits them.
          </>
        }
      >
        <Setting
          label="HQ repo"
          yamlKey="hq"
          help="Your HQ repo as owner/name. Empty: the factory stands alone, unless this host's HQ lists it."
          changed={dirty("hq")}
          htmlFor={`${ids}-hq`}
        >
          {text("hq", "Not set")}
        </Setting>
        {hq.warning && (
          <li role="alert" className="px-4 py-3 text-xs text-amber-700 dark:text-amber-400" data-testid="factory-hq-warning">
            {hq.warning}
          </li>
        )}
        {hq.violations.map((e) => (
          <li key={e} role="alert" className="px-4 py-3 text-xs text-destructive" data-testid="factory-hq-violation">
            {e}
          </li>
        ))}
        {hq.hq ? (
          <>
            <li className="space-y-0.5 px-4 py-3" data-testid="factory-hq">
              <p className="text-sm font-medium">HQ in use</p>
              <p className="font-mono text-xs text-muted-foreground [overflow-wrap:anywhere]">{hq.hq.path}</p>
              <p className="text-xs text-muted-foreground">
                {hq.hq.name}
                {hq.hq.repo ? ` (${hq.hq.repo})` : ""}, from {hq.hq.source}. Runs read it and never write to it.
              </p>
            </li>
            <HqPolicyRows hq={hq.hq} />
          </>
        ) : (
          !hq.warning && (
            <li className="px-4 py-3 text-sm text-muted-foreground" data-testid="factory-hq-none">
              No HQ applies to this factory on this host.
            </li>
          )
        )}
      </Group>

      <Group
        title="Owners"
        help={
          <>
            GitHub logins allowed to <code className="font-mono text-xs">/approve</code>,{" "}
            <code className="font-mono text-xs">/reject</code> or remove the gate label. Leave empty to use the repo's
            GitHub owner.
          </>
        }
      >
        {form.owners.map((login) => (
          <li key={login} className="flex items-start gap-3 px-4 py-3" data-testid="owner">
            <div className="min-w-0 flex-1 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-sm">{login}</span>
                <code className="font-mono text-[11px] text-muted-foreground">owners</code>
                {!initial.owners.includes(login) && <Unsaved />}
              </div>
            </div>
            <Button
              variant="ghost"
              size="icon"
              className="-my-1 size-8 shrink-0 text-muted-foreground"
              aria-label={`Remove owner ${login}`}
              onClick={() => setOwners(form.owners.filter((o) => o !== login))}
            >
              <Trash2Icon />
            </Button>
          </li>
        ))}
        {!form.owners.length && (
          <li className="px-4 py-3 text-sm text-muted-foreground">
            No owners listed; the repo's GitHub owner approves gated items.
          </li>
        )}
        {!!removedOwners.length && (
          <li className="px-4 py-3 text-xs text-amber-700 dark:text-amber-400" data-testid="owners-removed">
            Unsaved: removes {removedOwners.join(", ")}.
          </li>
        )}
        <li className="px-4 py-3">
          <form
            className="flex flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              addOwner()
            }}
          >
            <Input
              aria-label="Owner GitHub login to add"
              placeholder="GitHub login"
              className="h-8 min-w-0 flex-1 text-sm sm:max-w-48"
              value={addingOwner}
              onChange={(e) => setAddingOwner(e.target.value)}
              data-testid="owner-login-input"
            />
            <Button
              type="submit"
              size="sm"
              variant="outline"
              disabled={!addingOwner.trim() || form.owners.includes(addingOwner.trim())}
            >
              <PlusIcon /> Add owner
            </Button>
          </form>
        </li>
      </Group>

      <Group
        title="People"
        help={
          <>
            Maps a GitHub login to a person handle, so <code className="font-mono text-xs">hq brain recall</code> reads
            that person's preferences from <code className="font-mono text-xs">wiki/people/&lt;handle&gt;.md</code> in
            the factory brain.
          </>
        }
      >
        {form.people.map(([login, handle], i) => {
          const was = saved.get(login)
          const id = `${ids}-person-${i}`
          return (
            <li key={login} className="flex items-start gap-3 px-4 py-3" data-testid="person">
              <div className="min-w-0 flex-1 space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-sm">{login}</span>
                  <code className="font-mono text-[11px] text-muted-foreground">people</code>
                  {(!was || was.handle !== handle) && <Unsaved />}
                </div>
                <div className="flex items-center gap-2">
                  <Label htmlFor={id} className="shrink-0 text-xs text-muted-foreground">
                    Handle
                  </Label>
                  <Input
                    id={id}
                    className="h-8 min-w-0 flex-1 font-mono text-sm sm:max-w-xs"
                    value={handle}
                    aria-label={`Person handle for ${login}`}
                    data-testid="person-handle"
                    onChange={(e) => setPeople(form.people.map((p, j) => (j === i ? [login, e.target.value] : p)))}
                  />
                </div>
                {!was || was.handle !== handle ? (
                  <p className="text-xs text-muted-foreground">hq looks for its preference page once this is saved.</p>
                ) : was.pages.length ? (
                  was.pages.map((p) => (
                    <p key={p.layer} className="min-w-0 text-xs text-muted-foreground" data-testid="person-page">
                      Preferences in <span className="font-medium text-foreground">{p.layer}</span>:{" "}
                      <span className="break-all font-mono" title={p.path}>
                        {p.path}
                      </span>
                    </p>
                  ))
                ) : (
                  <p className="text-xs text-amber-700 dark:text-amber-400" data-testid="person-missing">
                    No <code className="font-mono">wiki/people/{handle}.md</code> in the factory brain, so recall finds
                    no preferences.
                  </p>
                )}
              </div>
              <Button
                variant="ghost"
                size="icon"
                className="-my-1 size-8 shrink-0 text-muted-foreground"
                aria-label={`Remove ${login}`}
                onClick={() => setPeople(form.people.filter(([l]) => l !== login))}
              >
                <Trash2Icon />
              </Button>
            </li>
          )
        })}
        {!form.people.length && <li className="px-4 py-3 text-sm text-muted-foreground">No people mapped.</li>}
        {!!removedPeople.length && (
          <li className="px-4 py-3 text-xs text-amber-700 dark:text-amber-400" data-testid="people-removed">
            Unsaved: removes {removedPeople.join(", ")}.
          </li>
        )}
        <li className="px-4 py-3">
          <form
            className="flex flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              addPerson()
            }}
          >
            <Input
              aria-label="GitHub login to add"
              placeholder="GitHub login"
              className="h-8 min-w-0 flex-1 text-sm sm:max-w-48"
              value={addingLogin}
              onChange={(e) => setAddingLogin(e.target.value)}
              data-testid="person-login-input"
            />
            <Input
              aria-label="Person handle to add"
              placeholder="handle"
              className="h-8 min-w-0 flex-1 font-mono text-sm sm:max-w-48"
              value={addingHandle}
              onChange={(e) => setAddingHandle(e.target.value)}
              data-testid="person-handle-input"
            />
            <Button
              type="submit"
              size="sm"
              variant="outline"
              disabled={!addingLogin.trim() || !addingHandle.trim() || logins.includes(addingLogin.trim())}
            >
              <PlusIcon /> Add person
            </Button>
          </form>
        </li>
      </Group>

      <Group
        title="Dream"
        help={
          <>
            Models <code className="font-mono text-xs">hq brain dream</code> passes to{" "}
            <code className="font-mono text-xs">brain.py</code> for this factory. Empty leaves{" "}
            <code className="font-mono text-xs">brain.py</code>'s default.
          </>
        }
      >
        {DREAM_ROLES.map(({ key: role, label, help }) => {
          const cur = form.dream[role]
          const orig = initial.dream[role]
          const roleDirty = cur.harness !== orig.harness || cur.model !== orig.model || cur.effort !== orig.effort
          return (
            <Setting
              key={role}
              label={label}
              yamlKey={`dream.${role}`}
              help={help}
              changed={roleDirty}
              stack
            >
              <div className="grid gap-2 sm:grid-cols-3">
                <select
                  aria-label={`${label} harness`}
                  data-testid={`dream-${role}-harness`}
                  className="h-8 rounded-md border bg-background px-2 text-sm"
                  value={cur.harness}
                  onChange={(e) => setDream(role, "harness", e.target.value)}
                >
                  <option value="">Default harness</option>
                  {dreamHarnesses.map((h) => (
                    <option key={h} value={h}>
                      {h}
                    </option>
                  ))}
                </select>
                <Input
                  aria-label={`${label} model`}
                  data-testid={`dream-${role}-model`}
                  className="h-8 font-mono text-sm"
                  placeholder="Default model"
                  value={cur.model}
                  onChange={(e) => setDream(role, "model", e.target.value)}
                />
                <select
                  aria-label={`${label} effort`}
                  data-testid={`dream-${role}-effort`}
                  className="h-8 rounded-md border bg-background px-2 text-sm"
                  value={cur.effort}
                  onChange={(e) => setDream(role, "effort", e.target.value)}
                >
                  <option value="">Default effort</option>
                  {dreamEfforts.map((ef) => (
                    <option key={ef} value={ef}>
                      {ef}
                    </option>
                  ))}
                </select>
              </div>
            </Setting>
          )
        })}
      </Group>

      <section className="space-y-2" aria-labelledby={`${ids}-wake-heading`}>
        <div className="space-y-0.5">
          <h2 id={`${ids}-wake-heading`} className="text-base font-semibold">
            Scheduled wake
          </h2>
          <p className="text-sm text-muted-foreground">
            Unattended <code className="font-mono text-xs">hq wake</code> settings in{" "}
            <code className="font-mono text-xs">hq.yml</code> <code className="font-mono text-xs">wake</code>, beside
            the live heartbeat and leases from GitHub.
          </p>
        </div>
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_18rem] lg:items-start">
          <ul className="divide-y rounded-lg border">
            <Setting
              label="Wake enabled"
              yamlKey="wake.enabled"
              help={
                <>
                  Allows scheduled <code className="font-mono">hq wake</code> runs to claim ready issues and process
                  follow-ups.
                </>
              }
              changed={form.wakeEnabled !== initial.wakeEnabled}
              htmlFor={`${ids}-wake-enabled`}
            >
              <Toggle
                id={`${ids}-wake-enabled`}
                value={form.wakeEnabled}
                initial={initial.wakeEnabled}
                onChange={setWakeEnabled}
                describedBy={`${ids}-wake-enabled-help`}
                testid="switch-wake-enabled"
              />
            </Setting>
            {WAKE_INT_FIELDS.map(({ key, label, help }) => {
              const fieldId = `${ids}-wake-${key}`
              const defVal = wake.defaults[key]
              const isDirty = form.wakeInts[key] !== initial.wakeInts[key]
              return (
                <Setting
                  key={key}
                  label={label}
                  yamlKey={`wake.${key}`}
                  help={`${help} Default: ${defVal}.`}
                  changed={isDirty}
                  htmlFor={fieldId}
                >
                  <Input
                    id={fieldId}
                    inputMode="numeric"
                    className="h-8 text-sm tabular-nums"
                    value={form.wakeInts[key]}
                    placeholder={String(defVal)}
                    aria-label={label}
                    aria-describedby={`${fieldId}-help`}
                    data-testid={`input-wake-${key}`}
                    onChange={(e) => setWakeInt(key, e.target.value)}
                  />
                </Setting>
              )
            })}
          </ul>
          <WakeStatusCard status={wakeStatus} readAt={wakeReadAt} refreshing={refreshing} onRefresh={onRefresh} />
        </div>
      </section>

      <SaveBar what="hq.yml" changed={changed} state={state} edits={edits} />
    </div>
  )
}

// ---------------------------------------------------------------- Setup: read first, expand to edit

/** A row that reads as text and opens its editor in place. `changed` marks an unsaved edit in it. */
function Row({
  label,
  open,
  onToggle,
  changed,
  editLabel,
  children,
  editor,
  testid,
}: {
  label: React.ReactNode
  open: boolean
  onToggle?: () => void
  changed?: boolean
  editLabel: string
  children: React.ReactNode
  editor?: React.ReactNode
  testid?: string
}) {
  return (
    <li data-testid={testid}>
      <div className="grid gap-x-4 gap-y-1 px-4 py-3 sm:grid-cols-[7rem_1fr_auto] sm:items-start">
        <div className="flex items-center gap-2 text-sm font-medium">
          {label}
          {changed && <Unsaved />}
        </div>
        <div className="min-w-0 text-sm">{children}</div>
        {onToggle && (
          <Button
            variant="ghost"
            size="sm"
            className="-ml-2.5 justify-self-start text-muted-foreground sm:-my-1 sm:ml-0"
            aria-expanded={open}
            aria-label={`${open ? "Done editing" : "Edit"} ${editLabel}`}
            onClick={onToggle}
          >
            {open ? <CheckIcon /> : <PencilIcon />} {open ? "Done" : "Edit"}
          </Button>
        )}
      </div>
      {open && editor && <div className="border-t bg-muted/30 px-4 py-3">{editor}</div>}
    </li>
  )
}

const Unsaved = ({ id }: { id?: string }) => (
  <Badge id={id} variant="outline" className="shrink-0 border-amber-300 text-amber-700 dark:border-amber-800 dark:text-amber-400">
    Unsaved
  </Badge>
)

const Rows = ({ children, label }: { children: React.ReactNode; label: string }) => (
  <ul aria-label={label} className="divide-y overflow-hidden rounded-lg border">
    {children}
  </ul>
)

function Head({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2">
      <h2 className="text-base font-semibold">{title}</h2>
      <div className="ml-auto flex items-center gap-2">{children}</div>
    </div>
  )
}

const STEP_LABEL: Record<string, string> = { spec: "Spec", build: "Build", check: "Check", done: "Done" }

/** A seat and its fallbacks as words: the harness by name, the model and effort, then each fallback. */
export function SeatChain({ seat, harnesses, role }: { seat: Seat; harnesses: Record<string, { name?: string }>; role?: boolean }) {
  const chain: Seat[] = []
  for (let s: Seat | null | undefined = seat; s; s = s.fallback) chain.push(s)
  const name = (h?: string) => (h && harnesses[h]?.name) || h || "no harness"
  const one = (s: Seat) => (
    <>
      <span className="font-medium">{name(s.harness)}</span> <span title={s.vendor}>{s.model ?? "no model"}</span>
      {s.effort && <span className="text-muted-foreground"> {s.effort}</span>}
    </>
  )
  return (
    <div className="space-y-0.5">
      <div>
        {role && seat.role && <span className="text-muted-foreground">{seat.role} · </span>}
        {one(seat)}
      </div>
      {chain.slice(1).map((s, i) => (
        <div key={i} className="text-xs text-muted-foreground">
          then {one(s)}
        </div>
      ))}
      {seat.reason && <div className="text-xs text-muted-foreground">Why: {seat.reason}</div>}
    </div>
  )
}

// ---------------------------------------------------------------- Lanes: hq.yml lanes and default_lane

type LaneRow = { name: string; description: string; steps: string; effort?: string }
type Lane = { description?: string; steps?: string[]; effort?: string }

/** The lanes as rows; Edit turns the list into the form, with its own save to hq.yml. */
export function LanesForm({ lanes, defaultLane, source, state }: { lanes: Record<string, Lane>; defaultLane: string | null; source: string; state: SaveState }) {
  const initial = React.useMemo(
    () => ({
      rows: Object.entries(lanes).map(([name, l]) => ({ name, description: l.description ?? "", steps: (l.steps ?? []).join(", "), effort: l.effort })) as LaneRow[],
      default_lane: defaultLane ?? undefined,
    }),
    [lanes, defaultLane],
  )
  const [form, setForm] = React.useState(initial)
  const [open, setOpen] = React.useState(false)
  const setRow = (i: number, patch: Partial<LaneRow>) => setForm((f) => ({ ...f, rows: f.rows.map((r, j) => (j === i ? { ...r, ...patch } : r)) }))
  const edits = (): Edits => ({
    "hq.yml": {
      lanes: Object.fromEntries(
        form.rows.map((r) => [r.name.trim(), { description: r.description, steps: list(r.steps), ...(r.effort ? { effort: r.effort } : {}) }]),
      ),
      default_lane: form.default_lane ?? null,
    },
  })
  const changed = JSON.stringify(form) !== JSON.stringify(initial)
  const laneChanged = (r: LaneRow) => JSON.stringify(r) !== JSON.stringify(initial.rows.find((x) => x.name === r.name))
  const names = form.rows.map((r) => r.name.trim()).filter(Boolean)
  return (
    <section className="space-y-3" aria-label="Lanes">
      <Head title="Lanes">
        <Button variant="outline" size="sm" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="edit-lanes">
          {open ? <CheckIcon /> : <PencilIcon />} {open ? "Done" : "Edit lanes"}
        </Button>
      </Head>
      <p className="-mt-1 text-sm text-muted-foreground">
        The steps a run goes through, from {source}.
      </p>
      {!open ? (
        <Rows label="Lanes">
          {form.rows.map((r) => (
            <li key={r.name} className="grid gap-x-4 gap-y-1 px-4 py-3 sm:grid-cols-[7rem_1fr]" data-testid="lane">
              <div className="flex items-center gap-2 text-sm font-medium">
                {r.name || "unnamed"}
                {r.name === form.default_lane && <Badge variant="secondary">Default</Badge>}
                {laneChanged(r) && <Unsaved />}
              </div>
              <div className="min-w-0 space-y-1 text-sm">
                {r.description && <p className="text-muted-foreground">{r.description}</p>}
                <p className="flex flex-wrap items-center gap-1.5">
                  {list(r.steps).map((step, i) => (
                    <React.Fragment key={i}>
                      {i > 0 && <ArrowRightIcon className="size-3 text-muted-foreground" aria-hidden />}
                      <span>{step}</span>
                    </React.Fragment>
                  ))}
                  {r.effort && <span className="ml-2 text-xs text-muted-foreground">effort {r.effort}</span>}
                </p>
              </div>
            </li>
          ))}
          {!form.rows.length && <li className="px-4 py-3 text-sm text-muted-foreground">No lanes: runs use the engine's default steps.</li>}
        </Rows>
      ) : (
        <div className="space-y-4" data-testid="lanes-form">
          <div className="max-w-xs">
            <Pick label="Default lane" value={form.default_lane} options={names} optional="none" onChange={(v) => setForm((f) => ({ ...f, default_lane: v }))} testid="default-lane" />
          </div>
          <ul className="space-y-3">
            {form.rows.map((r, i) => (
              <li key={i} className="grid gap-2 rounded-lg border p-3 sm:grid-cols-[10rem_1fr_1fr_7rem_auto] sm:items-end" data-testid="lane-row">
                <Field label="Lane" value={r.name} onChange={(v) => setRow(i, { name: v })} />
                <Field label="Description" value={r.description} onChange={(v) => setRow(i, { description: v })} />
                <Field label="Steps, comma-separated" value={r.steps} onChange={(v) => setRow(i, { steps: v })} />
                <Pick label="Effort" value={r.effort} options={["low", "medium", "high"]} optional="none" onChange={(v) => setRow(i, { effort: v })} />
                <Button variant="ghost" size="icon" className="size-8" aria-label={`Remove lane ${r.name}`} onClick={() => setForm((f) => ({ ...f, rows: f.rows.filter((_, j) => j !== i) }))}>
                  <Trash2Icon />
                </Button>
              </li>
            ))}
          </ul>
          <Button size="sm" variant="outline" onClick={() => setForm((f) => ({ ...f, rows: [...f.rows, { name: "", description: "", steps: "" }] }))}>
            <PlusIcon /> Add lane
          </Button>
        </div>
      )}
      {(open || changed || state.saved || state.failed) && <SaveBar what="hq.yml lanes" changed={changed} state={state} edits={edits} />}
    </section>
  )
}

// ---------------------------------------------------------------- Seats: roster.yml

/** One seat and its fallbacks. A top seat picks a role for its step; a per-repo seat also needs a reason. */
function SeatEditor({ label, seat, onChange, step, roles, harnesses, top = true, override = false, testid }: {
  label?: string
  seat: Seat
  onChange: (s: Seat) => void
  step: string
  roles: Roles
  harnesses: Harnesses
  top?: boolean
  override?: boolean
  testid?: string
}) {
  const offered = harnesses[seat.harness ?? ""]?.models ?? {}
  const set = (patch: Partial<Seat>) => onChange({ ...seat, ...patch })
  const harness = (h?: string) => {
    const vendor = Object.keys(harnesses[h ?? ""]?.models ?? {})[0]
    set({ harness: h, vendor, model: harnesses[h ?? ""]?.models[vendor]?.[0] })
  }
  return (
    <div className="space-y-2" data-testid={testid}>
      {label && <p className="text-xs font-medium">{label}</p>}
      <div className={cn("grid grid-cols-2 gap-2 sm:grid-cols-3", top ? "lg:grid-cols-[1fr_1fr_1fr_1.5fr_0.8fr]" : "lg:grid-cols-[1fr_1fr_1.5fr_0.8fr]")}>
        {top && (
          <Pick label="Role" value={seat.role} options={Object.keys(roles).filter((r) => roles[r].steps?.includes(step))} onChange={(v) => set({ role: v })} />
        )}
        <Pick label="Harness" value={seat.harness} options={Object.keys(harnesses)} onChange={harness} />
        <Pick label="Vendor" value={seat.vendor} options={Object.keys(offered)} onChange={(v) => set({ vendor: v, model: offered[v ?? ""]?.[0] })} />
        <Pick label="Model" value={seat.model} options={offered[seat.vendor ?? ""] ?? []} onChange={(v) => set({ model: v })} testid={testid && `${testid}-model`} />
        <Pick label="Effort" value={seat.effort} options={EFFORTS} onChange={(v) => set({ effort: v })} />
      </div>
      {override && <Field label="Why this repo differs from the default" value={seat.reason ?? ""} onChange={(v) => set({ reason: v })} />}
      <div className="border-l pl-3">
        {seat.fallback ? (
          <div className="space-y-2">
            <SeatEditor label="Then, if it is unavailable" seat={seat.fallback} onChange={(f) => set({ fallback: f })} step={step} roles={roles} harnesses={harnesses} top={false} />
            <Button variant="ghost" size="sm" onClick={() => set({ fallback: seat.fallback?.fallback ?? null })}>
              <Trash2Icon /> Remove this fallback
            </Button>
          </div>
        ) : (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => set({ fallback: { harness: seat.harness, model: seat.model, vendor: seat.vendor, effort: seat.effort, fallback: null } })}
          >
            <PlusIcon /> Add fallback
          </Button>
        )}
      </div>
    </div>
  )
}

/** seats.build.pool: untried builders. A save that leaves one here while no trial runs starts a trial in
 * scores/trials.jsonl; a candidate on the check seat's vendor fails `hq check all` unless different_vendors is false. */
function PoolEditor({ build, initial, checkVendor, harnesses, onChange }: {
  build: Seat
  initial: PoolEntry[]
  checkVendor?: string
  harnesses: Harnesses
  onChange: (pool: PoolEntry[]) => void
}) {
  const pool = build.pool ?? []
  const taken = (v: string, m: string) => (v === build.vendor && m === build.model) || pool.some((p) => p.vendor === v && p.model === m)
  // The first offered model that is neither the incumbent, already listed, nor on the check seat's vendor.
  const next = (): PoolEntry | undefined => {
    for (const [h, x] of Object.entries(harnesses))
      for (const [v, models] of Object.entries(x.models))
        for (const m of models) if (v !== checkVendor && !taken(v, m)) return { harness: h, vendor: v, model: m }
  }
  const candidate = next()
  const setAt = (i: number, entry: PoolEntry) => onChange(pool.map((p, j) => (j === i ? entry : p)))
  return (
    <section className="space-y-3" aria-label="Challenger pool">
      <Head title="Challenger pool">
        <Button size="sm" variant="outline" disabled={!candidate} onClick={() => candidate && onChange([...pool, candidate])} data-testid="pool-add">
          <PlusIcon /> Add challenger
        </Button>
      </Head>
      <p className="-mt-1 text-sm text-muted-foreground">
        Untried builders for the build seat. Saving with a challenger here starts a trial when none is running: it builds one in three
        jflow runs, 20 against the incumbent's 40, with the same check seat. Quality and Trials show how it goes.
      </p>
      {pool.length ? (
        <Rows label="Challenger pool">
          {pool.map((p, i) => {
            const offered = harnesses[p.harness ?? ""]?.models ?? {}
            const changed = JSON.stringify(p) !== JSON.stringify(initial[i])
            return (
              <li key={i} className="space-y-2 px-4 py-3" data-testid={`pool-entry-${i}`}>
                <div className="flex items-center gap-2 text-sm font-medium">
                  Challenger {i + 1}
                  {changed && <Unsaved />}
                  {checkVendor && p.vendor === checkVendor && (
                    <span className="text-xs font-normal text-red-700 dark:text-red-400">Same vendor as the check seat</span>
                  )}
                </div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-[1fr_1fr_1.5fr_auto] sm:items-end">
                  <Pick
                    label="Harness"
                    value={p.harness}
                    options={Object.keys(harnesses)}
                    onChange={(h) => {
                      const vendor = Object.keys(harnesses[h ?? ""]?.models ?? {})[0]
                      setAt(i, { harness: h, vendor, model: harnesses[h ?? ""]?.models[vendor]?.[0] })
                    }}
                  />
                  <Pick label="Vendor" value={p.vendor} options={Object.keys(offered)} onChange={(v) => setAt(i, { ...p, vendor: v, model: offered[v ?? ""]?.[0] })} />
                  <Pick label="Model" value={p.model} options={offered[p.vendor ?? ""] ?? []} onChange={(m) => setAt(i, { ...p, model: m })} testid={`pool-model-${i}`} />
                  <Button variant="ghost" size="sm" className="col-span-2 justify-self-start sm:col-span-1" onClick={() => onChange(pool.filter((_, j) => j !== i))}>
                    <Trash2Icon /> Remove
                  </Button>
                </div>
              </li>
            )
          })}
        </Rows>
      ) : (
        <p className="text-sm text-muted-foreground">No challengers: the build seat builds every run.</p>
      )}
      {initial.length > pool.length && !pool.length && (
        <p className="text-sm text-amber-700 dark:text-amber-400">Unsaved: removes every challenger.</p>
      )}
    </section>
  )
}

/** A per-repo seat as the form holds it; `id` keeps a row's editor and its Unsaved diff with it when an earlier
 * row is removed, and never reaches the file. */
type Override = { id: string; repo: string; step: string; seat: Seat }

/** roster.yml read as rows: seats by step, per-repo seats, the vendor rules, tools and secret names. Each row opens
 * its editor in place; every edit waits in one form, and one bar saves them together. */
export function AgentsForm({ roster, roles, harnesses, repos, state }: {
  roster: Roster
  roles: Roles
  harnesses: Harnesses
  repos: string[]
  state: SaveState
}) {
  const initial = React.useMemo(
    () => ({
      seats: roster.seats ?? {},
      overrides: Object.entries(roster.repos ?? {}).flatMap(([repo, e]) => Object.entries(e.seats ?? {}).map(([step, seat]) => ({ repo, step, seat }))).map((o, i) => ({ ...o, id: `o${i}` })) as Override[],
      different_vendors: bool(roster.different_vendors),
      other_vendor: roster.other_vendor ?? null,
      tools: (roster.tools ?? []).join(", "),
      secrets: (roster.secrets ?? []).join(", "),
    }),
    [roster],
  )
  const [form, setForm] = React.useState(initial)
  const [open, setOpen] = React.useState<Set<string>>(new Set())
  const toggle = (key: string) => setOpen((o) => (o.has(key) ? new Set([...o].filter((k) => k !== key)) : new Set([...o, key])))
  const set = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => setForm((f) => ({ ...f, [k]: v }))
  const setOverride = (id: string, patch: Partial<Override>) => set("overrides", form.overrides.map((o) => (o.id === id ? { ...o, ...patch } : o)))
  const added = React.useRef(0)
  const removed = initial.overrides.filter((o) => !form.overrides.some((x) => x.id === o.id))
  const edits = (): Edits => {
    const byRepo: Record<string, { seats: Record<string, Seat> }> = {}
    for (const o of form.overrides) (byRepo[o.repo] ??= { seats: {} }).seats[o.step] = o.seat // the id stays behind
    return {
      "roster.yml": {
        seats: form.seats,
        repos: form.overrides.length ? byRepo : null,
        different_vendors: unbool(form.different_vendors),
        other_vendor: form.other_vendor,
        tools: list(form.tools),
        secrets: list(form.secrets),
      },
    }
  }
  const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)
  const changed = !same(form, initial)
  const blank = (step: string): Seat => ({ ...(form.seats[step] ?? form.seats.build ?? {}), reason: "" })
  const add = (step: string) => {
    set("seats", { ...form.seats, [step]: { ...form.seats.build, role: undefined, fallback: null } })
    setOpen((o) => new Set([...o, `seat:${step}`]))
  }
  const vendors = form.different_vendors === "true" ? "Required" : form.different_vendors === "false" ? "Not required" : "Required (jflow's default)"
  return (
    <div className="space-y-8" data-testid="agents-form">
      <section className="space-y-3" aria-label="Seats">
        <Head title="Seats" />
        <p className="-mt-1 text-sm text-muted-foreground">Who runs each step of a run, and who takes over when that harness is unavailable.</p>
        <Rows label="Seats">
          {STEPS.map((step) => {
            const seat = form.seats[step]
            const key = `seat:${step}`
            return seat ? (
              <Row
                key={step}
                label={STEP_LABEL[step]}
                editLabel={`the ${step} seat`}
                open={open.has(key)}
                onToggle={() => toggle(key)}
                changed={!same(seat, initial.seats[step])}
                testid={`seat-row-${step}`}
                editor={
                  <SeatEditor
                    seat={seat}
                    onChange={(s) => set("seats", { ...form.seats, [step]: s })}
                    step={step}
                    roles={roles}
                    harnesses={harnesses}
                    testid={`seat-${step}`}
                  />
                }
              >
                <SeatChain seat={seat} harnesses={harnesses} role />
              </Row>
            ) : (
              <li key={step} className="grid gap-x-4 gap-y-1 px-4 py-3 sm:grid-cols-[7rem_1fr_auto] sm:items-center">
                <div className="text-sm font-medium">{STEP_LABEL[step]}</div>
                <div className="text-sm text-muted-foreground">No seat set.</div>
                <Button size="sm" variant="ghost" className="-ml-2.5 justify-self-start text-muted-foreground sm:-my-1 sm:ml-0" onClick={() => add(step)}>
                  <PlusIcon /> Add {step} seat
                </Button>
              </li>
            )
          })}
        </Rows>
      </section>

      {form.seats.build && (
        <PoolEditor
          build={form.seats.build}
          initial={initial.seats.build?.pool ?? []}
          checkVendor={form.different_vendors === "false" ? undefined : form.seats.check?.vendor}
          harnesses={harnesses}
          onChange={(pool) => {
            const build = { ...form.seats.build }
            delete build.pool // an empty pool leaves no key in roster.yml
            set("seats", { ...form.seats, build: pool.length ? { ...build, pool } : build })
          }}
        />
      )}

      <section className="space-y-3" aria-label="Per-repo seats">
        <Head title="Per-repo seats">
          <Button
            size="sm"
            variant="outline"
            disabled={!repos.length}
            onClick={() => {
              const id = `n${added.current++}`
              set("overrides", [...form.overrides, { id, repo: repos[0], step: "build", seat: blank("build") }])
              setOpen((o) => new Set([...o, `override:${id}`]))
            }}
          >
            <PlusIcon /> Add per-repo seat
          </Button>
        </Head>
        {!!removed.length && (
          <p className="text-sm text-amber-700 dark:text-amber-400" data-testid="overrides-removed">
            Unsaved: removes {removed.map((o) => `${o.repo} ${o.step}`).join(", ")}.
          </p>
        )}
        {form.overrides.length ? (
          <Rows label="Per-repo seats">
            {form.overrides.map((o) => (
              <Row
                key={o.id}
                label={STEP_LABEL[o.step] ?? o.step}
                editLabel={`the ${o.repo} ${o.step} seat`}
                open={open.has(`override:${o.id}`)}
                onToggle={() => toggle(`override:${o.id}`)}
                changed={!same(o, initial.overrides.find((x) => x.id === o.id))}
                testid="override"
                editor={
                  <div className="space-y-3">
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-[1fr_8rem_auto] sm:items-end">
                      <Pick label="Repo" value={o.repo} options={repos} onChange={(v) => setOverride(o.id, { repo: v ?? "" })} />
                      <Pick label="Step" value={o.step} options={STEPS} onChange={(v) => setOverride(o.id, { step: v ?? "build" })} />
                      <Button variant="ghost" size="sm" onClick={() => set("overrides", form.overrides.filter((x) => x.id !== o.id))}>
                        <Trash2Icon /> Remove
                      </Button>
                    </div>
                    <SeatEditor seat={o.seat} onChange={(s) => setOverride(o.id, { seat: s })} step={o.step} roles={roles} harnesses={harnesses} override />
                  </div>
                }
              >
                <div className="truncate font-mono text-xs text-muted-foreground" title={o.repo}>
                  {o.repo}
                </div>
                <SeatChain seat={o.seat} harnesses={harnesses} role />
              </Row>
            ))}
          </Rows>
        ) : (
          !removed.length && <p className="text-sm text-muted-foreground">Every repo uses the seats above.</p>
        )}
      </section>

      <section className="space-y-3" aria-label="Rules">
        <Head title="Rules" />
        <Rows label="Rules">
          <Row
            label="Vendors"
            editLabel="the vendor rule"
            open={open.has("vendors")}
            onToggle={() => toggle("vendors")}
            changed={form.different_vendors !== initial.different_vendors || !same(form.other_vendor, initial.other_vendor)}
            editor={
              <div className="space-y-3">
                <div className="max-w-xs">
                  <Pick
                    label="Builder and checker on different vendors"
                    value={form.different_vendors}
                    options={["true", "false"]}
                    optional="not set"
                    onChange={(v) => set("different_vendors", v)}
                  />
                </div>
                {form.other_vendor ? (
                  <div className="space-y-2">
                    <SeatEditor label="The check seat to use when build and check share a vendor" seat={form.other_vendor} onChange={(s) => set("other_vendor", s)} step="check" roles={roles} harnesses={harnesses} />
                    <Button variant="ghost" size="sm" onClick={() => set("other_vendor", null)}>
                      <Trash2Icon /> Remove this check seat
                    </Button>
                  </div>
                ) : (
                  <Button size="sm" variant="outline" onClick={() => set("other_vendor", { ...(form.seats.check ?? {}), fallback: null })}>
                    <PlusIcon /> Set a check seat for a shared vendor
                  </Button>
                )}
              </div>
            }
          >
            <p>
              Builder and checker on different vendors: <span className="font-medium">{vendors}</span>
            </p>
            {form.other_vendor && (
              <div className="mt-1 text-xs text-muted-foreground">
                When they share one, check with <SeatChain seat={form.other_vendor} harnesses={harnesses} />
              </div>
            )}
          </Row>
          <Row
            label="Tools"
            editLabel="tools and secret names"
            open={open.has("tools")}
            onToggle={() => toggle("tools")}
            changed={form.tools !== initial.tools || form.secrets !== initial.secrets}
            editor={
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Tools, comma-separated" value={form.tools} onChange={(v) => set("tools", v)} testid="roster-tools" />
                <Field label="Secret names, comma-separated, such as GH_TOKEN" value={form.secrets} onChange={(v) => set("secrets", v)} testid="roster-secrets" />
              </div>
            }
          >
            <div className="flex flex-wrap gap-1">
              {list(form.tools).map((t) => (
                <Badge key={t} variant="secondary">
                  {t}
                </Badge>
              ))}
              {!list(form.tools).length && <span className="text-muted-foreground">No tools</span>}
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-1">
              <span className="mr-1 text-xs text-muted-foreground">Secret names</span>
              {list(form.secrets).map((x) => (
                <Badge key={x} variant="outline" className="font-mono">
                  {x}
                </Badge>
              ))}
              {!list(form.secrets).length && <span className="text-xs text-muted-foreground">none</span>}
            </div>
          </Row>
        </Rows>
      </section>
      {(changed || state.saved || state.failed) && <SaveBar what="roster.yml" changed={changed} state={state} edits={edits} />}
    </div>
  )
}
