// One factory's six views: Overview, Queue, Setup, Quality, Improvement and Settings. Each reads
// /api/factories/<id>/<view>, which reads the factory's own files, git, GitHub and .hq/scores.db and writes nothing.
// Settings and Setup also edit hq.yml and roster.yml through config-forms.tsx, which saves only through git.
import * as React from "react"

import { Badge } from "@/components/ui/badge"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { VIEW_LABELS, type Factory, type State, type ViewData, type ViewName } from "@/lib/api"
import { ChevronRightIcon } from "lucide-react"
import { AgentsForm, LanesForm, SeatChain, SettingsForm, useSave, type RepoCheckout, type Roster, type Seat } from "./config-forms"
import { OverviewView } from "./overview"
import { QueueView, type QueueActions } from "./queue"
import { QualityView, type Benchmarks, type Scorecard } from "./quality"
import { DataTable, Empty, Loaded, Page, Section, useJSON, Warnings } from "./page"

type Missing = { missing?: string; error?: string }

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
  repos: RepoCheckout[]
  switches: Record<string, unknown>
  workflows: { file: string; name: string | null; triggers: string[]; yaml: string }[]
}



function MissingState({ data }: { data: Missing }) {
  if (data.error) return <Warnings title="Could not read" items={[data.error]} />
  return data.missing ? <Empty>{data.missing}</Empty> : null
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
  const state = useSave(factory.id, onSaved)
  return (
    <div className="space-y-10 pb-10">
      <p className="text-sm text-muted-foreground">
        This factory's <code className="font-mono text-xs">hq.yml</code>. A save runs{" "}
        <code className="font-mono text-xs">hq check all</code> first, then lands as a local commit or a pull request;
        nothing is written if the check fails.
      </p>
      <SettingsForm key={`${JSON.stringify([data.switches, data.repos])}:${state.round}`} switches={data.switches} repos={data.repos} state={state} />
      <section className="space-y-2" aria-labelledby="workflows-heading">
        <div className="space-y-0.5">
          <h2 id="workflows-heading" className="text-base font-semibold">
            Workflows
          </h2>
          <p className="text-sm text-muted-foreground">
            The GitHub Actions in this factory's <code className="font-mono text-xs">.github/workflows</code>, to read.
          </p>
        </div>
        {data.workflows.length ? (
          <ul className="divide-y rounded-lg border">
            {data.workflows.map((w) => (
              <li key={w.file}>
                <Collapsible className="group/wf" data-testid="workflow">
                  <CollapsibleTrigger className="flex w-full flex-wrap items-center gap-x-2 gap-y-1 px-4 py-3 text-left text-sm">
                    <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/wf:rotate-90" />
                    <span className="font-medium">{w.name ?? w.file}</span>
                    <span className="font-mono text-xs text-muted-foreground">{w.file}</span>
                    <span className="flex flex-wrap gap-1 sm:ml-auto">
                      {w.triggers.map((t) => (
                        <Badge key={t} variant="outline">
                          {t}
                        </Badge>
                      ))}
                    </span>
                  </CollapsibleTrigger>
                  <CollapsibleContent>
                    <pre className="overflow-x-auto border-t bg-muted/30 px-4 py-3 font-mono text-xs">{w.yaml}</pre>
                  </CollapsibleContent>
                </Collapsible>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No files in .github/workflows.</p>
        )}
      </section>
    </div>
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
    <Page trail={[factory.name, VIEW_LABELS[view]]} width={view === "overview" || view === "settings" ? "max-w-3xl" : view === "setup" || view === "queue" ? "max-w-4xl" : undefined}>
      {view === "overview" ? (
        <OverviewView key={factory.id} factory={factory} state={state} onOpen={actions.onOpen} />
      ) : view === "queue" ? (
        <QueueView factory={factory} state={state} actions={actions} />
      ) : (
        <Loader key={`${factory.id}/${view}`} factory={factory} view={view} />
      )}
    </Page>
  )
}
