// One factory's six views: Overview, Queue, Setup, Quality, Improvement and Settings. Each reads
// /api/factories/<id>/<view>, which reads the factory's own files, git, GitHub and .hq/scores.db and writes nothing.
// Settings and Setup also edit hq.yml and roster.yml through config-forms.tsx, which saves only through git.
import * as React from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { VIEW_LABELS, type Factory, type State, type FeedItem, type ViewData, type ViewName } from "@/lib/api"
import { ChevronRightIcon, MessageSquareIcon, PlayIcon } from "lucide-react"
import { AgentsForm, LanesForm, SeatChain, SettingsForm, useSave, type Roster, type Seat } from "./config-forms"
import { ItemTable } from "./global"
import { OverviewView } from "./overview"
import { QualityView, type Benchmarks, type Scorecard } from "./quality"
import { DataTable, Empty, Loaded, Page, RefreshButton, Section, useJSON, Warnings } from "./page"

type Missing = { missing?: string; error?: string }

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



function MissingState({ data }: { data: Missing }) {
  if (data.error) return <Warnings title="Could not read" items={[data.error]} />
  return data.missing ? <Empty>{data.missing}</Empty> : null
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

/** Setup on one page: lanes, then seats, per-repo seats and rules, each read as rows that open to edit in place;
 * roles and harnesses below as reference. */
function SetupView({ data, factory, onSaved }: { data: { agents: Agents; lanes: Lanes } } & Saving) {
  const lanes = useSave(factory.id, onSaved)
  const agents = useSave(factory.id, onSaved)
  const a = data.agents
  const editable = a.source === "roster.yml" && a.roster && a.roles && a.harnesses
  // A read-only seat arrives as its chain, first to last; SeatChain reads it nested, as roster.yml holds it.
  const nest = (chain: Seat[]) => chain.reduceRight<Seat | null>((next, s) => ({ ...s, fallback: next }), null)
  return (
    <div className="space-y-10 pb-10">
      <p className="text-sm text-muted-foreground">
        How this factory runs its work. A save runs <code className="font-mono text-xs">hq check all</code> first, then lands as
        a local commit or a pull request; nothing is written if the check fails.
      </p>
      <LanesForm key={`${JSON.stringify(data.lanes)}:${lanes.round}`} lanes={data.lanes.lanes} defaultLane={data.lanes.default_lane} source={data.lanes.source} state={lanes} />
      {a.missing || (a.error && !a.seats) ? (
        <Section title="Seats">
          <MissingState data={a} />
        </Section>
      ) : (
        <>
          <Warnings title="Problems in the seat files" items={a.errors ?? []} />
          {editable ? (
            <AgentsForm key={`${JSON.stringify(a.roster)}:${agents.round}`} roster={a.roster!} roles={a.roles!} harnesses={a.harnesses!} repos={factory.repos} state={agents} />
          ) : (
            <Section title="Seats">
              <p className="-mt-1 text-sm text-muted-foreground">From {a.source}. Read-only: hq web edits seats only in a roster.yml.</p>
              <ul aria-label="Seats" className="divide-y rounded-lg border">
                {Object.entries(a.seats ?? {}).map(([step, chain]) => (
                  <li key={step} className="grid gap-x-4 gap-y-1 px-4 py-3 sm:grid-cols-[7rem_1fr]">
                    <div className="text-sm font-medium capitalize">{step}</div>
                    <div className="text-sm">
                      <SeatChain seat={nest(chain as Seat[])!} harnesses={a.harnesses ?? {}} role />
                    </div>
                  </li>
                ))}
              </ul>
              {Object.keys(a.overrides ?? {}).length > 0 && (
                <ul aria-label="Per-repo seats" className="divide-y rounded-lg border">
                  {Object.entries(a.overrides ?? {}).flatMap(([repo, seats]) =>
                    Object.entries(seats).map(([step, chain]) => (
                      <li key={`${repo}:${step}`} className="grid gap-x-4 gap-y-1 px-4 py-3 sm:grid-cols-[7rem_1fr]">
                        <div className="text-sm font-medium capitalize">{step}</div>
                        <div className="min-w-0 text-sm">
                          <div className="truncate font-mono text-xs text-muted-foreground" title={repo}>
                            {repo}
                          </div>
                          <SeatChain seat={nest(chain as Seat[])!} harnesses={a.harnesses ?? {}} role />
                        </div>
                      </li>
                    )),
                  )}
                </ul>
              )}
              {(!!a.tools?.length || !!a.secrets?.length) && (
                <p className="text-sm text-muted-foreground">
                  Tools {a.tools?.length ? a.tools.join(", ") : "none"}
                  {!!a.secrets?.length && (
                    <>
                      {" · "}secret names <span className="font-mono text-xs text-foreground">{a.secrets.join(", ")}</span>
                    </>
                  )}
                </p>
              )}
            </Section>
          )}
        </>
      )}
      {a.roles && (
        <Section title="Roles">
          <ul aria-label="Roles" className="divide-y rounded-lg border">
            {Object.entries(a.roles).map(([name, r]) => (
              <li key={name} className="grid gap-x-4 gap-y-1 px-4 py-3 sm:grid-cols-[7rem_1fr]">
                <div className="text-sm font-medium">{name}</div>
                <div className="min-w-0 space-y-0.5 text-sm">
                  <p>{r.job}</p>
                  <p className="text-xs text-muted-foreground">
                    {r.steps?.length ? `Steps: ${r.steps.join(", ")}` : "No run steps"}
                    {r.skill && ` · skill ${r.skill}`}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {a.harnesses && (
        <Section title="Harnesses">
          <ul aria-label="Harnesses" className="divide-y rounded-lg border">
            {Object.entries(a.harnesses).map(([id, x]) => (
              <li key={id} className="grid gap-x-4 gap-y-1 px-4 py-3 sm:grid-cols-[7rem_1fr]">
                <div className="text-sm font-medium">{x.name || id}</div>
                <div className="min-w-0 space-y-1 text-sm">
                  <p className="text-muted-foreground">
                    <code className="font-mono text-xs text-foreground">{x.command}</code> · paid from {x.pays_from}
                    {!!x.wake?.length && ` · wakes on ${x.wake.join(", ")}`}
                  </p>
                  {Object.entries(x.models ?? {}).map(([vendor, models]) => (
                    <p key={vendor} className="text-xs">
                      <span className="text-muted-foreground">{vendor}</span> {models.join(", ")}
                    </p>
                  ))}
                  {!!x.secrets?.length && (
                    <p className="text-xs text-muted-foreground">
                      Secret names <span className="font-mono">{x.secrets.join(", ")}</span>
                    </p>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </Section>
      )}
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

function Loader({ factory, view }: { factory: Factory; view: Exclude<ViewName, "queue" | "overview"> }) {
  const state = useJSON<ViewData<{ agents: Agents; lanes: Lanes } & { scorecard: Scorecard; benchmarks: Benchmarks } & Improvement & Settings>>(
    `/api/factories/${factory.id}/${view}`,
  )
  const saving = { factory, onSaved: () => void state.reload() }
  return (
    <Loaded state={state}>
      {(data) =>
        view === "setup" ? (
          <SetupView data={data} {...saving} />
        ) : view === "quality" ? (
          <QualityView scorecard={data.scorecard} benchmarks={data.benchmarks} />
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

export function FactoryView({
  factory,
  view,
  state,
  actions,
}: {
  factory: Factory
  view: ViewName
  state: State
  actions: QueueActions
}) {
  return (
    <Page trail={[factory.name, VIEW_LABELS[view]]} width={view === "overview" ? "max-w-3xl" : view === "setup" ? "max-w-4xl" : undefined}>
      {view === "overview" ? (
        <OverviewView key={factory.id} factory={factory} state={state} onOpen={actions.onOpen} />
      ) : view === "queue" ? (
        <QueueView factory={factory} actions={actions} />
      ) : (
        <Loader key={`${factory.id}/${view}`} factory={factory} view={view} />
      )}
    </Page>
  )
}
