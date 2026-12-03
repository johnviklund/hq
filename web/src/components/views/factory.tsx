// One factory's six views: Overview, Queue, Setup, Quality, Improvement and Settings. Each reads
// /api/factories/<id>/<view>, which reads the factory's own files, git, GitHub and .hq/scores.db and writes nothing.
// Settings and Setup also edit hq.yml and roster.yml through config-forms.tsx, which saves only through git.
import * as React from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { VIEW_LABELS, type Factory, type FeedItem, type ViewData, type ViewName } from "@/lib/api"
import { ChevronRightIcon, MessageSquareIcon, PlayIcon } from "lucide-react"
import { AgentsForm, LanesForm, SettingsForm, useSave, type Roster } from "./config-forms"
import { ItemTable } from "./global"
import { DataTable, Empty, Loaded, Page, RefreshButton, Section, useJSON, Warnings } from "./page"

type Table = { title: string; headers: string[]; rows: unknown[][] }
type Seat = { role?: string; harness?: string; model?: string; vendor?: string; effort?: string; reason?: string }
type Missing = { missing?: string; error?: string }

type Overview = {
  purpose: string | null
  repos: string[]
  runs: { running: number; waiting: number }
  benchmarks: "none" | "pass" | "fail"
  benchmark_errors: string[]
  median_sessions: string | null
  corrections_per_change: number | null
  scores: string
}
type Queue = { columns: string[]; items: FeedItem[]; local_runs: { repo: string; slug: string; run: FeedItem["run"] }[]; errors: string[] }
type Agents = Missing & {
  source: string | null
  seats?: Record<string, Seat[]>
  overrides?: Record<string, Record<string, Seat[]>>
  roles?: Record<string, { job: string; steps: string[]; skill?: string | null }>
  harnesses?: Record<string, { name: string; command: string; pays_from: string; wake: string[]; models: Record<string, string[]>; secrets: string[] }>
  tools?: string[]
  secrets?: string[]
  errors?: string[]
  roster?: Roster
}
type Lanes = { source: string; default_lane: string | null; lanes: Record<string, { description?: string; steps?: string[]; effort?: string }> }
type Scorecard = Missing & { tables?: Table[]; skipped?: number; indexed_at?: string }
type Arm = {
  result: string
  arm: string
  seat: string
  graded: number
  groups: number
  found: number
  defects: number
  alarms: number
  minutes: number | null
  tokens: number | null
  verdict: "pass" | "fail" | null
  reason: string | null
}
type Benchmarks = Missing & {
  groups?: number
  incumbent?: { result: string; arm: string; stale: string | null }
  arms?: Arm[]
  gate?: "pass" | "fail"
  gate_errors?: string[]
}
type Lesson = { name: string; title: string; text: string }
type Decision = Record<string, unknown>
type Improvement = {
  lessons: { brain: string | null; lessons: Lesson[]; missing?: string }
  decisions: { records: Decision[]; total?: number; missing?: string }
}
type Settings = {
  repos: { repo: string; checkout: string | null; error: string | null }[]
  switches: Record<string, unknown>
  workflows: { file: string; name: string | null; triggers: string[]; yaml: string }[]
}

const seatText = (s?: Seat) => (s ? [s.harness, s.model, s.vendor, s.effort].filter(Boolean).join(" · ") : "")

function Stat({ title, value, note }: { title: string; value: React.ReactNode; note?: React.ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardDescription>{title}</CardDescription>
        <CardTitle className="text-2xl tabular-nums">{value}</CardTitle>
      </CardHeader>
      {note && <CardContent className="text-xs text-muted-foreground">{note}</CardContent>}
    </Card>
  )
}

function MissingState({ data }: { data: Missing }) {
  if (data.error) return <Warnings title="Could not read" items={[data.error]} />
  return data.missing ? <Empty>{data.missing}</Empty> : null
}

function OverviewView({ data }: { data: ViewData<Overview> }) {
  return (
    <>
      <p className="text-sm text-muted-foreground" data-testid="purpose">
        {data.purpose ?? "No PRODUCT.md purpose."}
      </p>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Stat title="Connected repos" value={data.repos.length} note={data.repos.join(", ") || "none"} />
        <Stat title="Runs" value={`${data.runs.running} running · ${data.runs.waiting} waiting`} />
        <Stat
          title="Benchmark gate"
          value={data.benchmarks}
          note={data.benchmarks === "none" ? "No benchmarks/ folder" : data.benchmark_errors.join(" ") || "Every check seat passes"}
        />
        <Stat title="Median sessions" value={data.median_sessions ?? "–"} note={data.scores} />
        <Stat title="Corrections per change" value={data.corrections_per_change ?? "–"} note={data.scores} />
      </div>
    </>
  )
}

export type QueueActions = {
  onOpen: (id: string) => void
  onStart: (target: string, factory: string) => Promise<void>
  onSpec: (target: string, factory: string) => Promise<void>
}

function QueueView({ factory, actions }: { factory: Factory; actions: QueueActions }) {
  const [backlog, setBacklog] = React.useState(false)
  const queue = useJSON<ViewData<Queue>>(`/api/factories/${factory.id}/queue${backlog ? "?backlog=1" : ""}`)
  const [target, setTarget] = React.useState("")
  const [error, setError] = React.useState<string | null>(null)
  const act = async (fn: () => Promise<void>) => {
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Tabs value={backlog ? "backlog" : "feed"} onValueChange={(v) => setBacklog(v === "backlog")}>
          <TabsList data-testid="backlog-toggle">
            <TabsTrigger value="feed">Feed</TabsTrigger>
            <TabsTrigger value="backlog">With Backlog</TabsTrigger>
          </TabsList>
        </Tabs>
        <RefreshButton loading={queue.loading} onClick={() => queue.reload(true)} />
        <form
          className="ml-auto flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (target.trim()) act(() => actions.onStart(target.trim(), factory.id))
          }}
        >
          <Input aria-label="Issue to run in this factory" placeholder="repo#N" value={target} onChange={(e) => setTarget(e.target.value)} className="h-8 w-40" />
          <Button type="submit" size="sm" disabled={!target.trim()}>
            <PlayIcon /> Start run
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={!target.trim()} onClick={() => act(() => actions.onSpec(target.trim(), factory.id))}>
            <MessageSquareIcon /> Spec in session
          </Button>
        </form>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <Loaded state={queue}>
        {(data) => (
          <>
            <Warnings title="Some repos could not be read" items={data.errors} />
            <ItemTable
              label="Queue"
              items={data.items}
              actions={(i) =>
                i.kind === "issue" && (
                  <>
                    <Button variant="ghost" size="sm" onClick={() => actions.onOpen(`${i.repo}#${i.number}`)}>
                      Open
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => act(() => actions.onStart(`${i.repo}#${i.number}`, factory.id))}>
                      <PlayIcon /> Start run
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => act(() => actions.onSpec(`${i.repo}#${i.number}`, factory.id))}>
                      <MessageSquareIcon /> Spec in session
                    </Button>
                  </>
                )
              }
            />
            {data.local_runs.length > 0 && (
              <Section title="Local runs">
                <DataTable
                  label="Local runs"
                  headers={["Repo", "Run", "Stage", "Seat", "Stop"]}
                  rows={data.local_runs.map((r) => [r.repo, `.jflow/${r.slug}`, r.run?.stage, r.run?.seat, r.run?.reason])}
                />
              </Section>
            )}
          </>
        )}
      </Loaded>
    </>
  )
}

type Saving = { factory: Factory; onSaved: () => void }

function AgentsTab({ data, factory, onSaved }: { data: Agents } & Saving) {
  const state = useSave(factory.id, onSaved)
  if (data.missing || (data.error && !data.seats)) return <MissingState data={data} />
  const editable = data.source === "roster.yml" && data.roster && data.roles && data.harnesses
  const seats = Object.entries(data.seats ?? {})
  const overrides = Object.entries(data.overrides ?? {}).flatMap(([repo, steps]) =>
    Object.entries(steps).map(([step, chain]) => [repo, step, seatText(chain[0]), chain[0]?.reason]),
  )
  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        From {data.source}
        {!editable && ". Read-only: hq web edits seats only in a roster.yml."}
      </p>
      <Warnings title="Problems in the seat files" items={data.errors ?? []} />
      {editable ? (
        <AgentsForm
          key={JSON.stringify(data.roster)}
          roster={data.roster!}
          roles={data.roles!}
          harnesses={data.harnesses!}
          repos={factory.repos}
          state={state}
        />
      ) : (
        <>
          <DataTable
            label="Seats"
            headers={["Step", "Role", "Harness", "Model", "Vendor", "Effort", "Fallbacks"]}
            rows={seats.map(([step, [s, ...rest]]) => [step, s.role, s.harness, s.model, s.vendor, s.effort, rest.map(seatText).join(" → ")])}
          />
          {overrides.length > 0 && <DataTable label="Per-repo seats" headers={["Repo", "Step", "Seat", "Reason"]} rows={overrides} />}
        </>
      )}
      {data.roles && (
        <Section title="Roles">
          <DataTable
            label="Roles"
            headers={["Role", "Job", "Steps", "Skill"]}
            rows={Object.entries(data.roles).map(([name, r]) => [name, r.job, (r.steps ?? []).join(", "), r.skill])}
          />
        </Section>
      )}
      {data.harnesses && (
        <Section title="Harnesses">
          <DataTable
            label="Harnesses"
            headers={["Harness", "Name", "Command", "Pays from", "Wake", "Models", "Secret names"]}
            rows={Object.entries(data.harnesses).map(([id, x]) => [
              id,
              x.name,
              x.command,
              x.pays_from,
              (x.wake ?? []).join(", "),
              Object.entries(x.models ?? {})
                .map(([v, ms]) => `${v}: ${ms.join(", ")}`)
                .join("; "),
              (x.secrets ?? []).join(", "),
            ])}
          />
        </Section>
      )}
      {data.tools && (
        <Section title="Tools and secret names">
          <div className="flex flex-wrap gap-1">
            {data.tools.map((t) => (
              <Badge key={t} variant="secondary">
                {t}
              </Badge>
            ))}
            {(data.secrets ?? []).map((s) => (
              <Badge key={s} variant="outline">
                {s}
              </Badge>
            ))}
          </div>
        </Section>
      )}
    </div>
  )
}

function LanesTab({ data, factory, onSaved }: { data: Lanes } & Saving) {
  const state = useSave(factory.id, onSaved)
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">From {data.source}. A save writes them to hq.yml.</p>
      <LanesForm key={JSON.stringify(data)} lanes={data.lanes} defaultLane={data.default_lane} state={state} />
    </div>
  )
}

function ScorecardTab({ data }: { data: Scorecard }) {
  if (!data.tables) return <MissingState data={data} />
  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        Read from .hq/scores.db, indexed {data.indexed_at}. Run `hq scores index` to refresh it. Skipped {data.skipped} runs with no
        run.jsonl.
      </p>
      {data.tables.map((t) => (
        <Section key={t.title} title={t.title}>
          <DataTable label={t.title} headers={t.headers} rows={t.rows} />
        </Section>
      ))}
    </div>
  )
}

function BenchmarksTab({ data }: { data: Benchmarks }) {
  if (!data.arms) return <MissingState data={data} />
  return (
    <div className="space-y-4">
      <p className="text-sm">
        Gate:{" "}
        <Badge data-testid="gate" variant={data.gate === "pass" ? "secondary" : "destructive"}>
          {data.gate}
        </Badge>{" "}
        <span className="text-muted-foreground">
          over {data.groups} seed groups; incumbent {data.incumbent?.result} {data.incumbent?.arm}
        </span>
      </p>
      <Warnings title="Gate failures" items={data.gate_errors ?? []} />
      {data.incumbent?.stale && <Warnings title="The incumbent is stale" items={[data.incumbent.stale]} />}
      <DataTable
        label="Benchmark results"
        headers={["Result", "Arm", "Seat", "Graded", "Found", "False alarms", "Check minutes", "Check tokens", "Verdict", "Reason"]}
        rows={data.arms.map((a) => [
          a.result,
          a.arm,
          a.seat,
          `${a.graded}/${a.groups}`,
          `${a.found}/${a.defects}`,
          a.alarms,
          a.minutes === null ? "unknown" : Math.round(a.minutes * 10) / 10,
          a.tokens ?? "unknown",
          a.verdict,
          a.reason,
        ])}
      />
    </div>
  )
}

function LessonsTab({ data }: { data: Improvement["lessons"] }) {
  if (!data.lessons.length) return <Empty>{data.missing ?? `No lessons in ${data.brain}/wiki/lessons.`}</Empty>
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">From {data.brain}/wiki/lessons</p>
      {data.lessons.map((l) => (
        <Collapsible key={l.name} className="group/lesson rounded-lg border">
          <CollapsibleTrigger className="flex w-full items-center gap-2 p-3 text-left text-sm font-medium">
            <ChevronRightIcon className="size-4 transition-transform group-data-[state=open]/lesson:rotate-90" />
            {l.title}
          </CollapsibleTrigger>
          <CollapsibleContent>
            <pre className="overflow-x-auto px-3 pb-3 text-xs whitespace-pre-wrap text-muted-foreground">{l.text}</pre>
          </CollapsibleContent>
        </Collapsible>
      ))}
    </div>
  )
}

function DecisionsTab({ data }: { data: Improvement["decisions"] }) {
  if (!data.records.length) return <Empty>{data.missing ?? "No decisions logged."}</Empty>
  const cols = ["at", "repo", "target", "kind", "decision", "reason", "actor", "source"]
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        scores/decisions.jsonl, newest first: {data.records.length} of {data.total}
      </p>
      <DataTable label="Decisions" headers={cols.map((c) => c[0].toUpperCase() + c.slice(1))} rows={data.records.map((r) => cols.map((c) => r[c]))} />
    </div>
  )
}

function SettingsView({ data, factory, onSaved }: { data: ViewData<Settings> } & Saving) {
  const repos = data.repos.map((r) => r.repo)
  const state = useSave(factory.id, onSaved)
  return (
    <>
      <Section title="hq.yml">
        <SettingsForm key={JSON.stringify([data.switches, repos])} switches={data.switches} repos={repos} state={state} />
      </Section>
      <Section title="Local checkouts">
        <DataTable
          label="Connected repos"
          headers={["Repo", "Local checkout"]}
          rows={data.repos.map((r) => [r.repo, r.checkout ?? `missing: ${r.error}`])}
        />
      </Section>
      <Section title="Workflows">
        {data.workflows.length ? (
          data.workflows.map((w) => (
            <Collapsible key={w.file} className="group/wf rounded-lg border" data-testid="workflow">
              <CollapsibleTrigger className="flex w-full items-center gap-2 p-3 text-left text-sm">
                <ChevronRightIcon className="size-4 transition-transform group-data-[state=open]/wf:rotate-90" />
                <span className="font-medium">{w.name ?? w.file}</span>
                <span className="font-mono text-xs text-muted-foreground">{w.file}</span>
                <span className="ml-auto flex flex-wrap gap-1">
                  {w.triggers.map((t) => (
                    <Badge key={t} variant="outline">
                      {t}
                    </Badge>
                  ))}
                </span>
              </CollapsibleTrigger>
              <CollapsibleContent>
                <pre className="overflow-x-auto px-3 pb-3 text-xs">{w.yaml}</pre>
              </CollapsibleContent>
            </Collapsible>
          ))
        ) : (
          <Empty>No .github/workflows files.</Empty>
        )}
      </Section>
    </>
  )
}

/** A view with two tabs, each showing part of one loaded JSON. */
function Tabbed<T>({ data, tabs }: { data: T; tabs: [string, (d: T) => React.ReactNode][] }) {
  return (
    <Tabs defaultValue={tabs[0][0]}>
      <TabsList>
        {tabs.map(([name]) => (
          <TabsTrigger key={name} value={name}>
            {name}
          </TabsTrigger>
        ))}
      </TabsList>
      {tabs.map(([name, render]) => (
        <TabsContent key={name} value={name} className="pt-4">
          {render(data)}
        </TabsContent>
      ))}
    </Tabs>
  )
}

function Loader({ factory, view }: { factory: Factory; view: Exclude<ViewName, "queue"> }) {
  const state = useJSON<ViewData<Overview & { agents: Agents; lanes: Lanes } & { scorecard: Scorecard; benchmarks: Benchmarks } & Improvement & Settings>>(
    `/api/factories/${factory.id}/${view}`,
  )
  const saving = { factory, onSaved: () => void state.reload() }
  return (
    <Loaded state={state}>
      {(data) =>
        view === "overview" ? (
          <OverviewView data={data} />
        ) : view === "setup" ? (
          <Tabbed
            data={data}
            tabs={[
              ["Agents", (d) => <AgentsTab data={d.agents} {...saving} />],
              ["Lanes", (d) => <LanesTab data={d.lanes} {...saving} />],
            ]}
          />
        ) : view === "quality" ? (
          <Tabbed
            data={data}
            tabs={[["Scorecard", (d) => <ScorecardTab data={d.scorecard} />], ["Benchmarks", (d) => <BenchmarksTab data={d.benchmarks} />]]}
          />
        ) : view === "improvement" ? (
          <Tabbed
            data={data}
            tabs={[["Lessons", (d) => <LessonsTab data={d.lessons} />], ["Decisions", (d) => <DecisionsTab data={d.decisions} />]]}
          />
        ) : (
          <SettingsView data={data} {...saving} />
        )
      }
    </Loaded>
  )
}

export function FactoryView({ factory, view, actions }: { factory: Factory; view: ViewName; actions: QueueActions }) {
  return (
    <Page trail={[factory.name, VIEW_LABELS[view]]}>
      {view === "queue" ? <QueueView factory={factory} actions={actions} /> : <Loader key={`${factory.id}/${view}`} factory={factory} view={view} />}
    </Page>
  )
}
