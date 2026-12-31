// One factory's six views: Overview, Queue, Setup, Quality, Improvement and Settings. Each reads
// /api/factories/<id>/<view>, which reads the factory's own files, git, GitHub and .hq/scores.db and writes nothing.
// Settings and Setup also edit hq.yml and roster.yml through config-forms.tsx, which saves only through git.

import * as React from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Switch } from "@/components/ui/switch"
import { ApiError, post, VIEW_LABELS, type Factory, type Inbox as InboxData, type State, type ViewData, type ViewName } from "@/lib/api"
import { ChevronRightIcon, PlayIcon } from "lucide-react"
import { AgentsForm, LanesForm, SeatChain, SettingsForm, useSave, type DataRulesSummary, type DreamConfig, type FactoryHq, type Knowledge, type Person, type RepoCheckout, type RepoReviewMap, type RepoRuleMap, type Roster, type Seat, type SettingsSwitches, type WakeConfig, type WakeStatus } from "./config-forms"
import { ImprovementView, type Improvement } from "./improvement"
import { OverviewView } from "./overview"
import { QueueView, type QueueActions } from "./queue"
import { QualityView, type Benchmarks, type IndexHealth, type Scorecard, type Trials } from "./quality"
import { Empty, Loaded, Page, ReadAt, RefreshButton, Section, useJSON, Warnings, type JSONState } from "./page"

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
type WorkflowItem = {
  file: string
  name: string | null
  triggers: string[]
  can_dispatch: boolean
  github_state: string | null
  enabled: boolean | null
  yaml: string
}
type Settings = {
  repos: RepoCheckout[]
  switches: SettingsSwitches
  repo_rules?: RepoRuleMap
  repo_review?: RepoReviewMap
  data_rules?: DataRulesSummary
  /** hq.yml `hq` and the HQ that applies, with its read-only org.yml policy, docs and vault names. */
  hq: FactoryHq
  owners: string[]
  people: Person[]
  knowledge: Knowledge
  dream?: DreamConfig
  wake: WakeConfig
  wake_status: WakeStatus
  workflows: WorkflowItem[]
  workflows_meta: { repo: string | null; writable: boolean; warning: string | null }
  read_at?: string | null
  wake_read_at?: string | null
  workflows_read_at?: string | null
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

function SettingsView({
  data,
  factory,
  loading,
  onReload,
  onSaved,
}: {
  data: ViewData<Settings>
  loading: boolean
  onReload: (refresh?: boolean) => Promise<void>
} & Saving) {
  const state = useSave(factory.id, onSaved)
  const [wfBusy, setWfBusy] = React.useState<string | null>(null)
  const [wfError, setWfError] = React.useState<string | null>(null)
  const [wfNotice, setWfNotice] = React.useState<string | null>(null)
  const [readOnlyFallback, setReadOnlyFallback] = React.useState(false)

  React.useEffect(() => {
    setReadOnlyFallback(false)
    setWfError(null)
  }, [data.workflows_meta.writable, data.workflows_meta.warning, data.workflows_read_at])

  const writable = data.workflows_meta.writable && !readOnlyFallback
  const wfWarnings = [data.workflows_meta.warning, wfError].filter((x): x is string => Boolean(x))

  const runWorkflowAction = async (file: string, action: "enable" | "disable" | "run") => {
    setWfBusy(`${file}:${action}`)
    setWfError(null)
    setWfNotice(null)
    try {
      await post(`/api/factories/${factory.id}/workflows`, { file, action })
      if (action === "run") {
        setWfNotice(`Dispatched ${file}.`)
      } else {
        await onReload(false)
      }
    } catch (e) {
      const msg = (e as Error).message
      setWfError(msg)
      if (!(e instanceof ApiError) || e.data.read_only === true || e.status >= 500) {
        setReadOnlyFallback(true)
      }
    } finally {
      setWfBusy(null)
    }
  }

  return (
    <div className="space-y-10 pb-10">
      <p className="text-sm text-muted-foreground">
        This factory's <code className="font-mono text-xs">hq.yml</code>. A save runs{" "}
        <code className="font-mono text-xs">hq check all</code> first, then lands as a local commit or a pull request;
        nothing is written if the check fails.
      </p>
      <SettingsForm
        key={`${JSON.stringify([data.switches, data.repos, data.repo_rules, data.repo_review, data.data_rules, data.hq, data.owners, data.people, data.knowledge, data.dream, data.wake])}:${state.round}`}
        switches={data.switches}
        repos={data.repos}
        repoRules={data.repo_rules}
        repoReview={data.repo_review}
        dataRules={data.data_rules}
        hq={data.hq}
        owners={data.owners}
        people={data.people}
        knowledge={data.knowledge}
        dream={data.dream}
        wake={data.wake}
        wakeStatus={data.wake_status}
        wakeReadAt={data.wake_read_at ?? data.read_at}
        refreshing={loading}
        onRefresh={() => void onReload(true)}
        state={state}
      />
      <section className="space-y-3" aria-labelledby="workflows-heading" data-testid="workflows-section">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="space-y-0.5">
            <h2 id="workflows-heading" className="text-base font-semibold">
              Workflows
            </h2>
            <p className="text-sm text-muted-foreground">
              The GitHub Actions in this factory's <code className="font-mono text-xs">.github/workflows</code>
              {data.workflows_meta.repo ? (
                <>
                  {" "}
                  for <span className="font-mono text-xs">{data.workflows_meta.repo}</span>.
                </>
              ) : (
                ", to read."
              )}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <ReadAt at={data.workflows_read_at ?? data.read_at} />
            <RefreshButton loading={loading} onClick={() => void onReload(true)} />
          </div>
        </div>
        {wfWarnings.length > 0 && (
          <Warnings
            title={writable ? "Workflow action failed" : "Workflow controls are read-only"}
            items={wfWarnings}
          />
        )}
        {wfNotice && (
          <p className="text-xs text-muted-foreground" role="status" data-testid="workflow-notice">
            {wfNotice}
          </p>
        )}
        {data.workflows.length ? (
          <ul className="divide-y rounded-lg border">
            {data.workflows.map((w) => {
              const toggling = wfBusy === `${w.file}:enable` || wfBusy === `${w.file}:disable`
              const running = wfBusy === `${w.file}:run`
              return (
                <li key={w.file} data-testid="workflow" data-workflow-file={w.file}>
                  <Collapsible className="group/wf">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 text-sm">
                      <CollapsibleTrigger className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1 text-left">
                        <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/wf:rotate-90" />
                        <span className="font-medium">{w.name ?? w.file}</span>
                        <span className="font-mono text-xs text-muted-foreground">{w.file}</span>
                        <span className="flex flex-wrap gap-1">
                          {w.triggers.map((t) => (
                            <Badge key={t} variant="outline">
                              {t}
                            </Badge>
                          ))}
                          {w.enabled === true && (
                            <Badge variant="secondary" data-testid={`workflow-state-${w.file}`}>
                              Enabled
                            </Badge>
                          )}
                          {w.enabled === false && (
                            <Badge variant="outline" data-testid={`workflow-state-${w.file}`}>
                              Disabled
                            </Badge>
                          )}
                        </span>
                      </CollapsibleTrigger>
                      {writable && (w.enabled !== null || w.can_dispatch) && (
                        <div className="flex shrink-0 items-center gap-2">
                          {w.enabled !== null && (
                            <Switch
                              aria-label={`Enable ${w.file}`}
                              checked={w.enabled}
                              disabled={wfBusy !== null}
                              data-testid={`workflow-toggle-${w.file}`}
                              onCheckedChange={(next) => void runWorkflowAction(w.file, next ? "enable" : "disable")}
                            />
                          )}
                          {w.can_dispatch && (
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={wfBusy !== null || toggling}
                              data-testid={`workflow-run-${w.file}`}
                              onClick={() => void runWorkflowAction(w.file, "run")}
                            >
                              <PlayIcon /> {running ? "Running…" : "Run now"}
                            </Button>
                          )}
                        </div>
                      )}
                    </div>
                    <CollapsibleContent>
                      <pre className="overflow-x-auto border-t bg-muted/30 px-4 py-3 font-mono text-xs">{w.yaml}</pre>
                    </CollapsibleContent>
                  </Collapsible>
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No files in .github/workflows.</p>
        )}
      </section>
    </div>
  )
}

function Loader({ factory, view }: { factory: Factory; view: Exclude<ViewName, "queue" | "overview"> }) {
  const state = useJSON<ViewData<{ agents: Agents; lanes: Lanes } & { index: IndexHealth; scorecard: Scorecard; benchmarks: Benchmarks; trials?: Trials } & Improvement & Settings>>(
    `/api/factories/${factory.id}/${view}`,
  )
  const saving = { factory, onSaved: () => void state.reload() }
  return (
    <Loaded state={state}>
      {(data) =>
        view === "setup" ? (
          <SetupView data={data} {...saving} />
        ) : view === "quality" ? (
          <QualityView index={data.index} scorecard={data.scorecard} benchmarks={data.benchmarks} trials={data.trials} />
        ) : view === "improvement" ? (
          <ImprovementView data={data} factoryId={factory.id} loading={state.loading} onReload={state.reload} />
        ) : (
          <SettingsView data={data} loading={state.loading} onReload={state.reload} {...saving} />
        )
      }
    </Loaded>
  )
}

export function FactoryView({
  factory,
  view,
  state,
  inbox,
  actions,
}: {
  factory: Factory
  view: ViewName
  state: State
  inbox: JSONState<InboxData>
  actions: QueueActions
}) {
  return (
    <Page trail={[factory.name, VIEW_LABELS[view]]} width={view === "overview" || view === "improvement" ? "max-w-3xl" : view === "setup" || view === "queue" || view === "settings" ? "max-w-4xl" : undefined}>
      {view === "overview" ? (
        <OverviewView key={factory.id} factory={factory} state={state} inbox={inbox} onOpen={actions.onOpen} />
      ) : view === "queue" ? (
        <QueueView factory={factory} state={state} actions={actions} />
      ) : (
        <Loader key={`${factory.id}/${view}`} factory={factory} view={view} />
      )}
    </Page>
  )
}
