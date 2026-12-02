// Settings and Setup's edit forms for hq.yml and roster.yml. A save POSTs only the keys a form owns to
// /api/factories/<id>/config; the server runs `hq check all` on the result first and lands it as a local commit
// or a pull request, so git stays the only store and a failing check changes nothing.
import * as React from "react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { CheckIcon, GitCommitHorizontalIcon, GitPullRequestIcon, PlusIcon, Trash2Icon } from "lucide-react"
import { Warnings } from "./page"

export type Seat = { role?: string; harness?: string; model?: string; vendor?: string; effort?: string; reason?: string; fallback?: Seat | null }
export type Roles = Record<string, { job: string; steps: string[]; skill?: string | null }>
export type Harnesses = Record<string, { models: Record<string, string[]> }>
export type Roster = {
  seats?: Record<string, Seat>
  repos?: Record<string, { seats: Record<string, Seat> }>
  different_vendors?: boolean
  other_vendor?: Seat
  tools?: string[]
  secrets?: string[]
}
type Edits = Partial<Record<"hq.yml" | "roster.yml", Record<string, unknown>>>
type Saved = { mode: "commit" | "pr"; files: string[]; commit: string; branch?: string | null; url?: string; reminder?: string | null; warnings: string[] }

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

/** POST one save, keeping the server's list of `hq check` errors; the caller reloads its view after a local commit so the form shows what git now holds. */
function useSave(factory: string, onSaved: () => void) {
  const [busy, setBusy] = React.useState<null | "commit" | "pr">(null)
  const [saved, setSaved] = React.useState<Saved | null>(null)
  const [failed, setFailed] = React.useState<{ error: string; errors: string[] } | null>(null)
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
        if (mode === "commit") onSaved()
      }
    } catch (e) {
      setFailed({ error: (e as Error).message, errors: [] })
    } finally {
      setBusy(null)
    }
  }
  return { busy, saved, failed, save }
}

/** The two ways to save, and what the last save did. */
function SaveBar({ what, changed, state, edits }: { what: string; changed: boolean; state: ReturnType<typeof useSave>; edits: () => Edits }) {
  const { busy, saved, failed, save } = state
  return (
    <div className="space-y-3 rounded-lg border bg-muted/30 p-3" data-testid="save-bar">
      <div className="flex flex-wrap items-center gap-2">
        <p className="mr-auto text-xs text-muted-foreground">
          {changed ? `Unsaved changes to ${what}.` : `No changes to ${what}.`} hq check all runs before anything is written.
        </p>
        <Button size="sm" disabled={!changed || busy !== null} onClick={() => save(edits(), "commit")} data-testid="save-commit">
          <GitCommitHorizontalIcon /> {busy === "commit" ? "Checking…" : "Save as commit"}
        </Button>
        <Button size="sm" variant="outline" disabled={!changed || busy !== null} onClick={() => save(edits(), "pr")} data-testid="save-pr">
          <GitPullRequestIcon /> {busy === "pr" ? "Checking…" : "Open pull request"}
        </Button>
      </div>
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
            {saved.reminder && <p data-testid="sync-reminder">{saved.reminder}</p>}
            {saved.warnings.map((w) => (
              <p key={w}>{w}</p>
            ))}
          </AlertDescription>
        </Alert>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- Settings: hq.yml switches and repos

const TEXT_SWITCHES = ["name", "gate_label", "gate_column"] as const
const BOOL_SWITCHES = ["jev", "hosted_agents", "env_paths"] as const

export function SettingsForm({ factory, switches, repos, onSaved }: { factory: string; switches: Record<string, unknown>; repos: string[]; onSaved: () => void }) {
  const initial = React.useMemo(
    () => ({
      values: {
        ...Object.fromEntries(TEXT_SWITCHES.map((k) => [k, String(switches[k] ?? "")])),
        ...Object.fromEntries(BOOL_SWITCHES.map((k) => [k, bool(switches[k])])),
        brain: switches.brain === undefined || switches.brain === null ? "" : String(switches.brain),
      } as Record<string, string | undefined>,
      repos,
    }),
    [switches, repos],
  )
  const [form, setForm] = React.useState(initial)
  const [adding, setAdding] = React.useState("")
  const state = useSave(factory, onSaved)
  const v = form.values
  const set = (k: string, value: string | undefined) => setForm((f) => ({ ...f, values: { ...f.values, [k]: value } }))
  const setRepos = (r: string[]) => setForm((f) => ({ ...f, repos: r }))
  const edits = (): Edits => ({
    "hq.yml": {
      ...Object.fromEntries(TEXT_SWITCHES.map((k) => [k, v[k] ?? ""])),
      ...Object.fromEntries(BOOL_SWITCHES.map((k) => [k, unbool(v[k])])),
      brain: v.brain?.trim() ? v.brain.trim() : null,
      repos: form.repos,
    },
  })
  const changed = JSON.stringify(form) !== JSON.stringify(initial)
  return (
    <div className="space-y-4" data-testid="settings-form">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {TEXT_SWITCHES.map((k) => (
          <Field key={k} label={k} value={v[k] ?? ""} onChange={(x) => set(k, x)} testid={`switch-${k}`} />
        ))}
        {BOOL_SWITCHES.map((k) => (
          <Pick key={k} label={k} value={v[k]} options={["true", "false"]} optional="unset" onChange={(x) => set(k, x)} testid={`switch-${k}`} />
        ))}
        <Field label="brain" value={v.brain ?? ""} placeholder="unset: path to hq-brain" onChange={(x) => set("brain", x)} testid="switch-brain" />
      </div>
      <div className="space-y-2">
        <p className="text-xs text-muted-foreground">repos: the owner/name repos this factory connects</p>
        <ul className="space-y-2" data-testid="repos-list">
          {form.repos.map((r, i) => (
            <li key={i} className="flex gap-2">
              <Input aria-label={`Repo ${i + 1}`} className="h-8 text-sm" value={r} onChange={(e) => setRepos(form.repos.map((x, j) => (j === i ? e.target.value : x)))} />
              <Button variant="ghost" size="icon" className="size-8" aria-label={`Remove ${r}`} onClick={() => setRepos(form.repos.filter((_, j) => j !== i))}>
                <Trash2Icon />
              </Button>
            </li>
          ))}
        </ul>
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (adding.trim()) {
              setRepos([...form.repos, adding.trim()])
              setAdding("")
            }
          }}
        >
          <Input aria-label="Repo to connect" placeholder="owner/name" className="h-8 text-sm" value={adding} onChange={(e) => setAdding(e.target.value)} />
          <Button type="submit" size="sm" variant="outline" disabled={!adding.trim()}>
            <PlusIcon /> Add repo
          </Button>
        </form>
      </div>
      <SaveBar what="hq.yml" changed={changed} state={state} edits={edits} />
    </div>
  )
}

// ---------------------------------------------------------------- Setup Lanes: hq.yml lanes and default_lane

type LaneRow = { name: string; description: string; steps: string; effort?: string }
type Lane = { description?: string; steps?: string[]; effort?: string }

export function LanesForm({ factory, lanes, defaultLane, onSaved }: { factory: string; lanes: Record<string, Lane>; defaultLane: string | null; onSaved: () => void }) {
  const initial = React.useMemo(
    () => ({
      rows: Object.entries(lanes).map(([name, l]) => ({ name, description: l.description ?? "", steps: (l.steps ?? []).join(", "), effort: l.effort })) as LaneRow[],
      default_lane: defaultLane ?? undefined,
    }),
    [lanes, defaultLane],
  )
  const [form, setForm] = React.useState(initial)
  const state = useSave(factory, onSaved)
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
  const names = form.rows.map((r) => r.name.trim()).filter(Boolean)
  return (
    <div className="space-y-4" data-testid="lanes-form">
      <div className="max-w-xs">
        <Pick label="default_lane" value={form.default_lane} options={names} optional="unset" onChange={(v) => setForm((f) => ({ ...f, default_lane: v }))} testid="default-lane" />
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
      <SaveBar what="hq.yml lanes" changed={changed} state={state} edits={edits} />
    </div>
  )
}

// ---------------------------------------------------------------- Setup Agents: roster.yml

/** One seat and its fallbacks. A top seat picks a role for its step; a per-repo seat also needs a reason. */
function SeatEditor({ label, seat, onChange, step, roles, harnesses, top = true, override = false, testid }: {
  label: string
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
      <p className="text-xs font-medium">{label}</p>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
        {top && (
          <Pick label="Role" value={seat.role} options={Object.keys(roles).filter((r) => roles[r].steps?.includes(step))} onChange={(v) => set({ role: v })} />
        )}
        <Pick label="Harness" value={seat.harness} options={Object.keys(harnesses)} onChange={harness} />
        <Pick label="Vendor" value={seat.vendor} options={Object.keys(offered)} onChange={(v) => set({ vendor: v, model: offered[v ?? ""]?.[0] })} />
        <Pick label="Model" value={seat.model} options={offered[seat.vendor ?? ""] ?? []} onChange={(v) => set({ model: v })} testid={testid && `${testid}-model`} />
        <Pick label="Effort" value={seat.effort} options={EFFORTS} onChange={(v) => set({ effort: v })} />
      </div>
      {override && <Field label="Reason for the change from the default" value={seat.reason ?? ""} onChange={(v) => set({ reason: v })} />}
      <div className="border-l pl-3">
        {seat.fallback ? (
          <div className="space-y-2">
            <SeatEditor label="Fallback" seat={seat.fallback} onChange={(f) => set({ fallback: f })} step={step} roles={roles} harnesses={harnesses} top={false} />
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

type Override = { repo: string; step: string; seat: Seat }

export function AgentsForm({ factory, roster, roles, harnesses, repos, onSaved }: {
  factory: string
  roster: Roster
  roles: Roles
  harnesses: Harnesses
  repos: string[]
  onSaved: () => void
}) {
  const initial = React.useMemo(
    () => ({
      seats: roster.seats ?? {},
      overrides: Object.entries(roster.repos ?? {}).flatMap(([repo, e]) => Object.entries(e.seats ?? {}).map(([step, seat]) => ({ repo, step, seat }))) as Override[],
      different_vendors: bool(roster.different_vendors),
      other_vendor: roster.other_vendor ?? null,
      tools: (roster.tools ?? []).join(", "),
      secrets: (roster.secrets ?? []).join(", "),
    }),
    [roster],
  )
  const [form, setForm] = React.useState(initial)
  const state = useSave(factory, onSaved)
  const set = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => setForm((f) => ({ ...f, [k]: v }))
  const setOverride = (i: number, patch: Partial<Override>) => set("overrides", form.overrides.map((o, j) => (j === i ? { ...o, ...patch } : o)))
  const edits = (): Edits => {
    const byRepo: Record<string, { seats: Record<string, Seat> }> = {}
    for (const o of form.overrides) (byRepo[o.repo] ??= { seats: {} }).seats[o.step] = o.seat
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
  const changed = JSON.stringify(form) !== JSON.stringify(initial)
  const blank = (step: string): Seat => ({ ...(form.seats[step] ?? form.seats.build ?? {}), reason: "" })
  return (
    <div className="space-y-6" data-testid="agents-form">
      <div className="space-y-4">
        {STEPS.map((step) =>
          form.seats[step] ? (
            <div key={step} className="rounded-lg border p-3">
              <SeatEditor label={`${step} seat`} seat={form.seats[step]} onChange={(s) => set("seats", { ...form.seats, [step]: s })} step={step} roles={roles} harnesses={harnesses} testid={`seat-${step}`} />
            </div>
          ) : (
            <Button key={step} size="sm" variant="outline" onClick={() => set("seats", { ...form.seats, [step]: { ...form.seats.build, role: undefined, fallback: null } })}>
              <PlusIcon /> Add {step} seat
            </Button>
          ),
        )}
      </div>
      <div className="space-y-3">
        <p className="text-sm font-semibold">Per-repo seats</p>
        {form.overrides.map((o, i) => (
          <div key={i} className="space-y-2 rounded-lg border p-3" data-testid="override">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-[1fr_8rem_auto] sm:items-end">
              <Pick label="Repo" value={o.repo} options={repos} onChange={(v) => setOverride(i, { repo: v ?? "" })} />
              <Pick label="Step" value={o.step} options={STEPS} onChange={(v) => setOverride(i, { step: v ?? "build" })} />
              <Button variant="ghost" size="sm" onClick={() => set("overrides", form.overrides.filter((_, j) => j !== i))}>
                <Trash2Icon /> Remove
              </Button>
            </div>
            <SeatEditor label="Seat" seat={o.seat} onChange={(s) => setOverride(i, { seat: s })} step={o.step} roles={roles} harnesses={harnesses} override />
          </div>
        ))}
        <Button size="sm" variant="outline" disabled={!repos.length} onClick={() => set("overrides", [...form.overrides, { repo: repos[0], step: "build", seat: blank("build") }])}>
          <PlusIcon /> Add per-repo seat
        </Button>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Pick label="different_vendors" value={form.different_vendors} options={["true", "false"]} optional="unset" onChange={(v) => set("different_vendors", v)} />
        <Field label="tools, comma-separated" value={form.tools} onChange={(v) => set("tools", v)} testid="roster-tools" />
        <Field label="secrets: names only, such as GH_TOKEN" value={form.secrets} onChange={(v) => set("secrets", v)} testid="roster-secrets" className="sm:col-span-2" />
      </div>
      <div className="space-y-2 rounded-lg border p-3">
        {form.other_vendor ? (
          <>
            <SeatEditor label="other_vendor: the check seat jflow uses when build and check share a vendor" seat={form.other_vendor} onChange={(s) => set("other_vendor", s)} step="check" roles={roles} harnesses={harnesses} />
            <Button variant="ghost" size="sm" onClick={() => set("other_vendor", null)}>
              <Trash2Icon /> Remove other_vendor
            </Button>
          </>
        ) : (
          <Button size="sm" variant="outline" onClick={() => set("other_vendor", { ...(form.seats.check ?? {}), fallback: null })}>
            <PlusIcon /> Set other_vendor
          </Button>
        )}
      </div>
      <SaveBar what="roster.yml" changed={changed} state={state} edits={edits} />
    </div>
  )
}
