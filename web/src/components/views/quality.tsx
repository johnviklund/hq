// One factory's Quality view: PRODUCT.md's "How we know it works" numbers and which way they move, the check-seat
// benchmark gate, then the evidence behind them: seats, repos, retrieval and every scored run. Read-only, from .hq/scores.db and
// benchmarks/ through /api/factories/<id>/quality.
import * as React from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { cn } from "@/lib/utils"
import { ArrowDownIcon, ArrowUpIcon, CircleCheckIcon, CircleXIcon, SearchIcon, TriangleAlertIcon } from "lucide-react"
import { DataTable, Empty, Section, Warnings } from "./page"

type Table = { title: string; headers: string[]; rows: unknown[][] }
type Missing = { missing?: string; error?: string }
type Numbers = {
  runs: number
  done: number
  corrections_per_change: number | null
  sessions: number | null
  fix_rounds: number | null
  hours: number | null
  active_minutes: number | null
  cost: number | null
  escaped: number | null
  unswept: number
}
type Run = {
  repo: string
  slug: string
  status: string
  start_at: string | null
  healthy: number | boolean | null
  health_reason: string | null
  builder_model: string | null
  builder_effort: string | null
  checker_model: string | null
  checker_effort: string | null
  sessions: number | null
  checks: number | null
  fix_rounds: number | null
  defects: number | null
  first_check_clean: boolean | null
  hours_spec_to_end: number | null
  corrections: number | null
  escaped: number | null
  sweep: string | null
  active_minutes: number | null
  cost: number | null
}
/** `hq scores`' index report: whether .hq/scores.db can be trusted, and what it covers of the repos this factory may show. */
export type IndexHealth = {
  state: "current" | "outdated" | "unknown"
  reason: string
  recovery: string
  readable: boolean
  refreshed_at: string | null
  github: boolean
  sources: {
    name: string
    kind: "github" | "local"
    runs: number
    latest: string | null
    without_slop: number
    partial: boolean
    problems: string[]
  }[]
  problems: string[]
}
export type Scorecard = Missing & {
  tables?: Table[]
  skipped?: number | null // null when only a total that counts hidden repos is known
  indexed_at?: string
  health?: { days: number; until: string; recent: Numbers; earlier: Numbers; all: Numbers }
  runs?: Run[]
}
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
/** `hq trials status`' Trials table: each row a trial, newest first, its cells named by the headers. */
export type Trials = Missing & { headers?: string[]; rows?: unknown[][] }
export type Benchmarks = Missing & {
  groups?: number
  incumbent?: { result: string; arm: string; stale: string | null }
  arms?: Arm[]
  gate?: "pass" | "fail"
  gate_errors?: string[]
  margin?: number
  alarm_cap?: number
}

/** A figure as a person reads it: at most two decimals, no trailing zeros; a dash when there is none. */
function num(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–"
  return String(Math.round(v * 10 ** digits) / 10 ** digits)
}
const pct = (v: unknown) => (typeof v === "number" ? `${Math.round(v * 100)}%` : "–")
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 })
/** Active agent minutes or API-equivalent cost: "unknown" where some step's usage or a model's price is missing. */
const minutes = (v: unknown) => (typeof v === "number" ? num(v, 1) : "unknown")
const dollars = (v: unknown) =>
  typeof v !== "number" ? "unknown" : v > 0 && v < 0.01 ? "<$0.01" : usd.format(v)
const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 })
/** An ISO time's UTC date, the date the server counts a run by, as a local Date at midnight. */
function utcDay(iso: string | null | undefined): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "")
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null
}
/** A stored UTC time in the reader's own time zone. */
const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
const shift = (d: Date, days: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + days)
const day = (d: Date | null) => (d ? d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "–")
/** Text from the server with `commands` in backticks, the commands set as code. */
const withCode = (text: string) =>
  text.split(/`([^`]+)`/).map((part, i) =>
    i % 2 ? (
      <code key={i} className="font-mono text-xs">
        {part}
      </code>
    ) : (
      part
    ),
  )
const FEW = 5 // fewer runs than this in a window or a seat are shown, but too thin to compare
const seat = (model: string | null, effort: string | null) => [model, effort].filter(Boolean).join(" ") || "–"
const Num = ({ className, ...props }: React.ComponentProps<typeof TableCell>) => (
  <TableCell className={cn("text-right tabular-nums", className)} {...props} />
)
const NumHead = ({ className, ...props }: React.ComponentProps<typeof TableHead>) => (
  <TableHead className={cn("text-right", className)} {...props} />
)
const Frame = ({ children }: { children: React.ReactNode }) => <div className="rounded-lg border">{children}</div>

type QualityData = { index: IndexHealth; scorecard: Scorecard; benchmarks: Benchmarks; trials?: Trials }

export function QualityView({ index, scorecard, benchmarks, trials }: QualityData) {
  const [repo, setRepo] = React.useState("all")
  const runsRef = React.useRef<HTMLDivElement>(null)
  const runs = scorecard.runs ?? []
  // A Repos row names a repo the way the scorecard does: its short name, or its full name when two share one.
  const pick = (label: string) => {
    const match = runs.find((r) => r.repo === label || r.repo.endsWith(`/${label}`) || label.endsWith(`/${r.repo}`))
    if (!match) return
    setRepo(match.repo)
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches
    runsRef.current?.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" })
  }
  return (
    <div className="space-y-10">
      {scorecard.tables && scorecard.health ? (
        <Health card={scorecard} index={index} />
      ) : (
        <Section title="How we know it works">
          <IndexStatus index={index} />
          {/* Without a readable index the status has said why there are no numbers. */}
          {index.readable && scorecard.error && <Warnings title="Could not show the scores index" items={[scorecard.error]} />}
        </Section>
      )}
      <Gate data={benchmarks} />
      {trials && <TrialsSection data={trials} index={index} />}
      {scorecard.tables && (
        <>
          <Seats table={scorecard.tables.find((t) => t.title === "Seats")} />
          <Repos table={scorecard.tables.find((t) => t.title === "Repos")} onPick={pick} />
          <Retrieval table={scorecard.tables.find((t) => t.title === "Retrieval")} />
          <div ref={runsRef} className="scroll-mt-4">
            <Runs runs={runs} repo={repo} setRepo={setRepo} />
          </div>
          {scorecard.tables
            .filter((t) => t.title === "Judge scores")
            .map((t) => (
              <Section key={t.title} title={t.title}>
                <DataTable label={t.title} headers={t.headers} rows={t.rows} />
              </Section>
            ))}
        </>
      )}
    </div>
  )
}

const STATE_TONE = {
  current: "border-emerald-300 text-emerald-700 dark:border-emerald-800 dark:text-emerald-400",
  outdated: "border-amber-300 text-amber-700 dark:border-amber-800 dark:text-amber-400",
  unknown: "",
}

/** The index's state in one line, with the command that refreshes it. */
function IndexLine({ index }: { index: IndexHealth }) {
  return (
    <p className="text-sm" data-testid="index-state">
      <Badge variant="outline" className={cn("mr-2 capitalize", STATE_TONE[index.state])}>
        {index.state}
      </Badge>
      {index.reason}{" "}
      <span className="text-muted-foreground">{withCode(`Run \`${index.recovery}\` to refresh it.`)}</span>
    </p>
  )
}

/** Whether the scores index can be trusted, when it was refreshed and what it read of each repo. */
function IndexStatus({ index }: { index: IndexHealth }) {
  return (
    <div className="space-y-2 rounded-lg border p-4" role="group" aria-label="Score index" data-testid="index-health">
      <IndexLine index={index} />
      {index.refreshed_at && (
        <p className="text-sm text-muted-foreground">
          Refreshed {when(index.refreshed_at)}.
          {index.github && " GitHub sources are as of then and are not checked live."}
        </p>
      )}
      {index.sources.length > 0 && (
        <ul aria-label="Sources" className="space-y-1 text-sm">
          {index.sources.map((s, i) => (
            <li key={i} className="break-words">
              <span className="font-medium">{s.name}</span>{" "}
              <span className="text-muted-foreground">
                {s.kind === "github" ? "GitHub" : "local"} · {s.runs} {s.runs === 1 ? "run" : "runs"} ·{" "}
                {s.latest ? `latest record ${when(s.latest)}` : "no dated record"}
                {s.without_slop > 0 && ` · ${s.without_slop} ${s.without_slop === 1 ? "run" : "runs"} without Slop`}
              </span>
              {s.problems.length > 0 && <span className="text-destructive"> · {s.problems.join(", ")}</span>}
            </li>
          ))}
        </ul>
      )}
      {index.problems.length > 0 && (
        <p className="text-sm text-destructive">Score files in scores/: {index.problems.join(", ")}</p>
      )}
    </div>
  )
}

const TRIAL_MEASURES = ["Corrections per run", "Escaped-defect rate", "Whole-loop cost (USD)"]

/** Builder challenger trials from scores/trials.jsonl: the active one's runs against its horizon, then each closed
 * trial's comparison numbers and verdict. Read-only; roster.yml seats.build.pool and `hq trials sync` drive them. */
function TrialsSection({ data, index }: { data: Trials; index: IndexHealth }) {
  if (data.error || data.missing || !data.headers || !data.rows?.length)
    return (
      <Section title="Trials">
        <IndexLine index={index} />
        {data.error ? <Warnings title="Could not read the trials" items={[data.error]} /> : <Empty>{withCode(data.missing ?? "No trials yet.")}</Empty>}
      </Section>
    )
  const headers = data.headers
  const trials = data.rows.map((row) => Object.fromEntries(headers.map((h, i) => [h, row[i]])) as Record<string, unknown>)
  return (
    <Section title="Trials">
      <IndexLine index={index} />
      <p className="-mt-1 text-sm text-muted-foreground">
        A challenger from the build seat's pool takes one in three eligible jflow runs until it has 20 runs against the
        incumbent's 40. It wins only when quality holds within 2 standard errors and it is clearly better.
      </p>
      <ul aria-label="Trials" className="space-y-3">
        {trials.map((t) => (
          <TrialCard key={String(t["Trial"])} t={t} />
        ))}
      </ul>
    </Section>
  )
}

function TrialCard({ t }: { t: Record<string, unknown> }) {
  const status = String(t["Status"])
  const active = status === "active"
  const tone =
    status === "won"
      ? "border-emerald-300 text-emerald-700 dark:border-emerald-800 dark:text-emerald-400"
      : status === "lost" || status === "vetoed"
        ? "border-red-300 text-red-700 dark:border-red-800 dark:text-red-400"
        : ""
  const progress = (label: string) => {
    const [done, of] = String(t[label] ?? "0 of 0").split(" of ").map(Number)
    const share = of ? Math.min(done / of, 1) : 0
    return (
      <div key={label} className="space-y-1">
        <div className="flex justify-between text-xs text-muted-foreground">
          <span>{label}</span>
          <span className="tabular-nums">{String(t[label])}</span>
        </div>
        <div className="h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-label={label} aria-valuenow={done} aria-valuemin={0} aria-valuemax={of}>
          <div className="h-full rounded-full bg-primary" style={{ width: `${share * 100}%` }} />
        </div>
      </div>
    )
  }
  return (
    <li className="space-y-3 rounded-lg border p-4" data-testid="trial">
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 text-sm font-medium break-words">
          {String(t["Challenger"])} <span className="text-muted-foreground">against</span> {String(t["Incumbent"])}
        </span>
        <span className="text-xs text-muted-foreground">{String(t["Effort"])} effort</span>
        <Badge variant="outline" className={cn("ml-auto capitalize", tone)}>
          {status}
        </Badge>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">{["Challenger runs", "Incumbent runs"].map(progress)}</div>
      {!active && (
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[12rem_1fr]">
          {TRIAL_MEASURES.map((m) => (
            <React.Fragment key={m}>
              <dt className="text-muted-foreground">{m}</dt>
              <dd className="tabular-nums">{t[m] ? `${String(t[m])}, challenger vs incumbent` : "unknown"}</dd>
            </React.Fragment>
          ))}
        </dl>
      )}
      <p className="text-sm text-muted-foreground">
        <span className="font-mono text-xs">{String(t["Trial"])}</span> · {active ? "Running: no verdict before the horizon unless a veto fires." : String(t["Verdict"] ?? "")}
      </p>
    </li>
  )
}

const MEASURES: {
  key: keyof Numbers
  label: string
  note: string
  digits?: number
  show?: (v: number | null) => string
}[] = [
  { key: "corrections_per_change", label: "Corrections per change", note: "PRs or queue items sent back, per run" },
  { key: "sessions", label: "Sessions per run", note: "median of finished runs", digits: 1 },
  { key: "fix_rounds", label: "Fix rounds per run", note: "median of finished runs", digits: 1 },
  { key: "hours", label: "Hours from spec to done", note: "median of finished runs", digits: 1 },
  {
    key: "active_minutes",
    label: "Active agent minutes per run",
    note: "median of finished runs with usage on every step after the spec",
    digits: 1,
    show: minutes,
  },
  {
    key: "cost",
    label: "Cost per run",
    note: "API-equivalent USD from prices.yml, every step after the spec, median",
    show: dollars,
  },
  { key: "escaped", label: "Escaped defects", note: "fixes found within seven days of done" },
]

/** PRODUCT.md's measures for the last `days` days, the same span before, and all time. Lower is better for each. */
function Health({ card, index }: { card: Scorecard; index: IndexHealth }) {
  const h = card.health!
  const until = utcDay(h.until)!
  const recent = `${day(shift(until, 1 - h.days))} – ${day(until)}`
  const earlier = `${day(shift(until, 1 - 2 * h.days))} – ${day(shift(until, -h.days))}`
  // Arrows only where both windows hold enough runs; escaped defects only once the recent runs are all swept.
  const enough = h.recent.runs >= FEW && h.earlier.runs >= FEW
  const [few, span] = h.earlier.runs < FEW ? [h.earlier.runs, `${h.days} days before`] : [h.recent.runs, `last ${h.days} days`]
  const thin = `${few === 0 ? "No runs" : few === 1 ? "Only 1 run" : `Only ${few} runs`} in the ${span}: too few`
  return (
    <Section title="How we know it works">
      <IndexStatus index={index} />
      <p className="text-sm text-muted-foreground" data-testid="indexed">
        {h.all.runs} scored runs, from <code className="font-mono text-xs">.hq/scores.db</code>.
        {!!card.skipped &&
          ` ${card.skipped} ${card.skipped === 1 ? "run has" : "runs have"} no run.jsonl and ${card.skipped === 1 ? "is" : "are"} left out.`}
      </p>
      <Frame>
        <Table aria-label="How we know it works" data-testid="health">
          <TableHeader>
            <TableRow>
              <TableHead>Measure</TableHead>
              <NumHead title={recent}>
                Last {h.days} days{" "}
                <span className="hidden font-normal text-muted-foreground sm:inline">· {h.recent.runs} runs</span>
              </NumHead>
              <NumHead className="hidden sm:table-cell" title={earlier}>
                {h.days} days before <span className="font-normal text-muted-foreground">· {h.earlier.runs} runs</span>
              </NumHead>
              <NumHead className="hidden sm:table-cell">All time</NumHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {MEASURES.map((m) => {
              const now = h.recent[m.key]
              const was = h.earlier[m.key]
              // A window with no finished runs has nothing to measure: a dash, not unknown.
              const show = (n: Numbers) => (n.done && m.show ? m.show(n[m.key]) : num(n[m.key], m.digits))
              return (
                <TableRow key={m.key}>
                  <TableCell className="py-2.5 whitespace-normal">
                    <div className="font-medium">{m.label}</div>
                    <div className="text-xs text-muted-foreground">
                      {m.key === "escaped" && h.all.unswept
                        ? `${m.note}; ${h.all.unswept} ${h.all.unswept === 1 ? "run is" : "runs are"} not swept yet, so more may come`
                        : m.note}
                    </div>
                  </TableCell>
                  <Num>
                    <span className="inline-flex items-center justify-end gap-2">
                      {enough && !(m.key === "escaped" && h.recent.unswept) && (
                        <Change now={now} was={was} digits={m.digits} />
                      )}
                      <span className="text-base font-semibold">{show(h.recent)}</span>
                    </span>
                  </Num>
                  <Num className="hidden text-muted-foreground sm:table-cell">
                    {show(h.earlier)}
                  </Num>
                  <Num className="hidden sm:table-cell">{show(h.all)}</Num>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </Frame>
      <p className="text-xs text-muted-foreground" data-testid="windows">
        Runs count by the UTC date they started: the last {h.days} days are {recent}, the {h.days} days before are{" "}
        {earlier}.{!enough && ` ${thin} to show which way the numbers move.`}
      </p>
    </Section>
  )
}

/** Which way a measure moved against the earlier span; every measure here is better when lower. */
function Change({ now, was, digits }: { now: number | null; was: number | null; digits?: number }) {
  if (now === null || was === null) return null
  const delta = Math.round((now - was) * 10 ** (digits ?? 2)) / 10 ** (digits ?? 2)
  if (delta === 0) return <span className="text-xs text-muted-foreground">no change</span>
  const better = delta < 0
  const Icon = better ? ArrowDownIcon : ArrowUpIcon
  return (
    <span
      className={cn(
        "inline-flex items-center gap-0.5 text-xs font-medium",
        better ? "text-emerald-700 dark:text-emerald-400" : "text-red-700 dark:text-red-400",
      )}
      title={`${better ? "Better" : "Worse"}: ${num(was, digits)} in the span before`}
    >
      <Icon className="size-3" aria-hidden />
      <span className="sr-only">{better ? "down, better, by" : "up, worse, by"}</span>
      {num(Math.abs(delta), digits)}
    </span>
  )
}

/** The check-seat benchmark gate: one status line, then every replay, newest first, the incumbent marked. */
function Gate({ data }: { data: Benchmarks }) {
  if (data.error || !data.arms)
    return (
      <Section title="Check-seat gate">
        {data.error ? (
          <Warnings title="Could not read benchmarks" items={[data.error]} />
        ) : (
          <Empty>{withCode(data.missing ?? "No benchmarks.")}</Empty>
        )}
      </Section>
    )
  const incumbent = data.incumbent?.result?.replace(/^results\//, "")
  const bar = data.arms.find((a) => a.result === incumbent && a.arm === data.incumbent?.arm)
  const arms = [...data.arms].sort((a, b) => b.result.localeCompare(a.result))
  const pass = data.gate === "pass"
  return (
    <Section title="Check-seat gate">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm" data-testid="gate-status">
        <span
          data-testid="gate"
          className={cn(
            "inline-flex items-center gap-1.5 font-medium",
            pass ? "text-emerald-700 dark:text-emerald-400" : "text-red-700 dark:text-red-400",
          )}
        >
          {pass ? <CircleCheckIcon className="size-4" /> : <CircleXIcon className="size-4" />}
          {pass ? "Passing" : "Failing"}
        </span>
        <span className="text-muted-foreground">
          Each check seat in use needs one replay over all {data.groups} seed groups with at most {data.alarm_cap} false
          alarms on the clean runs that finds at most {data.margin} fewer defects than the incumbent,{" "}
          {data.incumbent?.arm}
          {bar && ` (${bar.found} of ${bar.defects})`}, and at least 1 when the incumbent found any. One replay is
          noisy, so the gate blocks only clear regressions.
        </span>
      </div>
      <Warnings title="Gate failures" items={data.gate_errors ?? []} />
      {data.incumbent?.stale && <Warnings title="The incumbent is stale" items={[data.incumbent.stale]} />}
      <Frame>
        <Table aria-label="Benchmark replays">
          <TableHeader>
            <TableRow>
              <TableHead>Replay</TableHead>
              <TableHead className="hidden md:table-cell">Seat</TableHead>
              <NumHead>Found</NumHead>
              <NumHead>False alarms</NumHead>
              <NumHead className="hidden sm:table-cell">Minutes</NumHead>
              <NumHead className="hidden sm:table-cell">Tokens</NumHead>
              <TableHead className="hidden sm:table-cell">Verdict</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {arms.map((a) => (
              <TableRow key={`${a.result}/${a.arm}`}>
                <TableCell className="whitespace-normal">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{a.result}</span>
                    {a === bar && <Badge variant="secondary">Incumbent</Badge>}
                  </div>
                  <div className="text-xs text-muted-foreground md:hidden">{a.seat}</div>
                  <div className="mt-1 text-sm sm:hidden">
                    <Verdict arm={a} />
                  </div>
                  {a.graded < a.groups && (
                    <div className="text-xs text-muted-foreground">
                      {a.graded} of {a.groups} groups graded
                    </div>
                  )}
                </TableCell>
                <TableCell className="hidden md:table-cell">
                  <div>{a.arm}</div>
                  <div className="text-xs text-muted-foreground">{a.seat}</div>
                </TableCell>
                <Num>
                  {a.found}
                  <span className="text-muted-foreground"> / {a.defects}</span>
                </Num>
                <Num className={cn(a.alarms > (data.alarm_cap ?? 0) && "font-medium text-red-700 dark:text-red-400")}>{a.alarms}</Num>
                <Num className="hidden sm:table-cell">{num(a.minutes, 0)}</Num>
                <Num className="hidden sm:table-cell">{a.tokens === null ? "–" : compact.format(a.tokens)}</Num>
                <TableCell className="hidden min-w-56 whitespace-normal sm:table-cell">
                  <Verdict arm={a} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Frame>
    </Section>
  )
}

/** A replay's verdict against the incumbent, and why it fails. */
function Verdict({ arm: a }: { arm: Arm }) {
  return (
    <>
      {a.verdict === null ? (
        <span className="text-muted-foreground">No bar</span>
      ) : (
        <span
          className={cn(
            "inline-flex items-center gap-1 font-medium",
            a.verdict === "pass" ? "text-emerald-700 dark:text-emerald-400" : "text-red-700 dark:text-red-400",
          )}
        >
          {a.verdict === "pass" ? <CircleCheckIcon className="size-3.5" /> : <CircleXIcon className="size-3.5" />}
          {a.verdict === "pass" ? "Pass" : "Fail"}
        </span>
      )}
      {a.reason && <div className="text-xs text-muted-foreground">{a.reason}</div>}
    </>
  )
}

/** The Seats table split by role: who built and who checked, with the numbers that matter for each. */
function Seats({ table }: { table?: Table }) {
  if (!table) return null
  const rows = table.rows as [
    string,
    string,
    string,
    number,
    number | null,
    number | null,
    number | null,
    number | null,
    number | null,
    number | string | null,
    number | string | null,
  ][]
  const role = (r: string) => rows.filter((x) => x[0] === r).sort((a, b) => b[3] - a[3])
  return (
    <Section title="Seats">
      <p className="-mt-1 text-sm text-muted-foreground">
        Finished, healthy runs only. Sessions and fix rounds are medians; slop is the average number of slop lines a
        run's diff adds. A builder's active minutes and cost are medians over its whole runs after the spec, the checks
        they caused included; a checker's are medians per check. A seat with fewer than {FEW} runs is greyed: too few to
        compare.
      </p>
      <div className="space-y-6">
        {(["builder", "checker"] as const).map((r) => (
          <div key={r} className="min-w-0 space-y-2">
            <h3 className="text-sm font-medium">{r === "builder" ? "Builder" : "Checker"}</h3>
            <Frame>
              <Table aria-label={`${r} seats`}>
                <TableHeader>
                  <TableRow>
                    <TableHead>Model</TableHead>
                    <NumHead>Runs</NumHead>
                    <NumHead>Sessions</NumHead>
                    <NumHead>Fix rounds</NumHead>
                    {r === "checker" && <NumHead title="Defects found per check">Defects / check</NumHead>}
                    {r === "checker" && (
                      <NumHead title="Share of runs whose first check found nothing">First check clean</NumHead>
                    )}
                    <NumHead>Slop</NumHead>
                    <NumHead title={r === "builder" ? "Median active agent minutes per run" : "Median per check"}>
                      Active min
                    </NumHead>
                    <NumHead title={r === "builder" ? "Median API-equivalent cost per run" : "Median per check"}>
                      Cost
                    </NumHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {role(r).map((x) => (
                    <TableRow key={`${x[1]} ${x[2]}`} className={cn(x[3] < FEW && "text-muted-foreground")}>
                      <TableCell>
                        <span className={cn(x[3] >= FEW && "font-medium")}>{x[1]}</span>
                        <span className="text-muted-foreground"> {x[2]}</span>
                      </TableCell>
                      <Num>{x[3]}</Num>
                      <Num>{num(x[4], 1)}</Num>
                      <Num>{num(x[5], 1)}</Num>
                      {r === "checker" && <Num>{num(x[6])}</Num>}
                      {r === "checker" && <Num>{pct(x[7])}</Num>}
                      <Num>{num(x[8])}</Num>
                      <Num>{minutes(x[9])}</Num>
                      <Num>{dollars(x[10])}</Num>
                    </TableRow>
                  ))}
                  {!role(r).length && (
                    <TableRow>
                      <TableCell colSpan={9} className="text-center text-muted-foreground">
                        No finished runs yet
                      </TableCell>
                    </TableRow>
                  )}
                </TableBody>
              </Table>
            </Frame>
          </div>
        ))}
      </div>
    </Section>
  )
}

/** Corrections per repo, the total as the table's foot. */
function Repos({ table, onPick }: { table?: Table; onPick: (label: string) => void }) {
  if (!table) return null
  const rows = table.rows as [string, number, number, number | null][]
  const total = rows[rows.length - 1]
  return (
    <Section title="Repos">
      <p className="-mt-1 text-sm text-muted-foreground">Pick a repo to see its runs.</p>
      <Frame>
        <Table aria-label="Repos">
          <TableHeader>
            <TableRow>
              <TableHead>Repo</TableHead>
              <NumHead>Scored runs</NumHead>
              <NumHead>Corrections</NumHead>
              <NumHead>Corrections per change</NumHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.slice(0, -1).map((r) => (
              <TableRow key={r[0]}>
                <TableCell>
                  <Button
                    variant="link"
                    className="h-auto p-0 font-medium text-foreground underline decoration-muted-foreground/40 underline-offset-4 hover:decoration-foreground"
                    onClick={() => onPick(r[0])}
                    aria-label={`Show ${r[0]}'s runs`}
                    title={`Show ${r[0]}'s runs`}
                  >
                    {r[0]}
                  </Button>
                </TableCell>
                <Num>{r[1]}</Num>
                <Num>{r[2]}</Num>
                <Num>{num(r[3])}</Num>
              </TableRow>
            ))}
          </TableBody>
          {total && (
            <TableFooter>
              <TableRow>
                <TableCell>All repos</TableCell>
                <Num>{total[1]}</Num>
                <Num>{total[2]}</Num>
                <Num>{num(total[3])}</Num>
              </TableRow>
            </TableFooter>
          )}
        </Table>
      </Frame>
    </Section>
  )
}

/** `hq scores`' Retrieval table: finished runs split by whether `jflow.py recall` returned knowledge. */
function Retrieval({ table }: { table?: Table }) {
  if (!table) return null
  const rows = table.rows as [string, number, number | null, number | null, number | null][]
  return (
    <Section title="Retrieval">
      <p className="-mt-1 text-sm text-muted-foreground">
        Finished runs split by <code className="font-mono text-xs">jflow.py recall</code>: on when a lookup returned
        knowledge, empty when lookups found none, error when every lookup failed, off when none ran. A dash means no
        run had the number; a state with fewer than {FEW} runs is greyed: too few to compare.
      </p>
      <Frame>
        <Table aria-label="Retrieval">
          <TableHeader>
            <TableRow>
              <TableHead>Retrieval</TableHead>
              <NumHead>Finished runs</NumHead>
              <NumHead>Corrections per change</NumHead>
              <NumHead title="Share of runs whose first check found nothing">First check clean</NumHead>
              <NumHead>Median fix rounds</NumHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={r[0]} className={cn(r[1] < FEW && "text-muted-foreground")}>
                <TableCell className="font-medium">{r[0]}</TableCell>
                <Num>{r[1]}</Num>
                <Num>{num(r[2])}</Num>
                <Num>{pct(r[3])}</Num>
                <Num>{num(r[4], 1)}</Num>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Frame>
    </Section>
  )
}

const SHOWN = 20

/** Every scored run, newest first, with search and repo and status filters. */
function Runs({ runs, repo, setRepo }: { runs: Run[]; repo: string; setRepo: (repo: string) => void }) {
  const [query, setQuery] = React.useState("")
  const [status, setStatus] = React.useState("all")
  const [all, setAll] = React.useState(false)
  const repos = [...new Set(runs.map((r) => r.repo))].sort()
  const statuses = [...new Set(runs.map((r) => r.status))].sort()
  const words = query.trim().toLowerCase()
  const shown = runs
    .filter(
      (r) =>
        (repo === "all" || r.repo === repo) &&
        (status === "all" || r.status === status) &&
        (!words || `${r.repo} ${r.slug} ${r.builder_model} ${r.checker_model}`.toLowerCase().includes(words)),
    )
    .sort((a, b) => (b.start_at ?? "").localeCompare(a.start_at ?? ""))
  const filtered = repo !== "all" || status !== "all" || !!words
  return (
    <Section title="Runs">
      <div className="flex flex-wrap items-center gap-2">
        <InputGroup className="h-8 w-full sm:w-64">
          <InputGroupAddon>
            <SearchIcon />
          </InputGroupAddon>
          <InputGroupInput
            aria-label="Search runs"
            placeholder="Search runs"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </InputGroup>
        <Select value={repo} onValueChange={setRepo}>
          <SelectTrigger
            aria-label="Repo"
            data-testid="repo-filter"
            size="sm"
            className="flex-1 text-xs sm:w-40 sm:flex-none"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All repos</SelectItem>
            {repos.map((r) => (
              <SelectItem key={r} value={r}>
                {r}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={status} onValueChange={setStatus}>
          <SelectTrigger
            aria-label="Status"
            data-testid="run-status-filter"
            size="sm"
            className="flex-1 text-xs sm:w-36 sm:flex-none"
          >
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
        <span
          className="w-full text-right text-xs text-muted-foreground tabular-nums sm:ml-auto sm:w-auto"
          data-testid="runs-count"
        >
          {filtered ? `${shown.length} of ${runs.length}` : runs.length} runs
        </span>
      </div>
      <Frame>
        <Table aria-label="Runs">
          <TableHeader>
            <TableRow>
              <TableHead>Run</TableHead>
              <TableHead>Started</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="hidden lg:table-cell">Builder</TableHead>
              <TableHead className="hidden lg:table-cell">Checker</TableHead>
              <NumHead>Sessions</NumHead>
              <NumHead>Fix rounds</NumHead>
              <NumHead>Defects</NumHead>
              <NumHead>Hours</NumHead>
              <NumHead>Corrections</NumHead>
              <NumHead>Escaped</NumHead>
              <NumHead title="Active agent minutes over every step after the spec">Active min</NumHead>
              <NumHead title="API-equivalent USD over every step after the spec, from prices.yml">Cost</NumHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(all ? shown : shown.slice(0, SHOWN)).map((r) => (
              <TableRow key={`${r.repo}/${r.slug}`}>
                <TableCell>
                  {/* A GitHub-mode run's slug is its issue number: hq#102 reads as one name. */}
                  <div className="font-medium">{r.slug.startsWith("#") ? `${r.repo}${r.slug}` : r.slug}</div>
                  {!r.slug.startsWith("#") && <div className="text-xs text-muted-foreground">{r.repo}</div>}
                </TableCell>
                <TableCell className="tabular-nums">{day(utcDay(r.start_at))}</TableCell>
                <TableCell>
                  {!r.healthy && r.healthy !== null ? (
                    <span
                      className="inline-flex items-center gap-1"
                      title={`Unhealthy: ${r.health_reason ?? "no reason recorded"}`}
                    >
                      {r.status}
                      <TriangleAlertIcon className="size-3.5 text-amber-600" aria-hidden />
                      <span className="sr-only">, unhealthy: {r.health_reason ?? "no reason recorded"}</span>
                    </span>
                  ) : (
                    r.status
                  )}
                </TableCell>
                <TableCell className="hidden text-muted-foreground lg:table-cell">
                  {seat(r.builder_model, r.builder_effort)}
                </TableCell>
                <TableCell className="hidden text-muted-foreground lg:table-cell">
                  {seat(r.checker_model, r.checker_effort)}
                </TableCell>
                <Num>{num(r.sessions)}</Num>
                <Num>{num(r.fix_rounds)}</Num>
                <Num>{num(r.defects)}</Num>
                <Num>{num(r.hours_spec_to_end, 1)}</Num>
                <Num>{num(r.corrections)}</Num>
                <Num
                  title={
                    r.sweep === "open"
                      ? "Still inside its seven days"
                      : r.sweep === "due"
                        ? "Past its seven days, not swept yet"
                        : undefined
                  }
                >
                  {num(r.escaped)}
                  {(r.sweep === "open" || r.sweep === "due") && <span className="text-muted-foreground">*</span>}
                </Num>
                <Num>{minutes(r.active_minutes)}</Num>
                <Num>{dollars(r.cost)}</Num>
              </TableRow>
            ))}
            {!shown.length && (
              <TableRow>
                <TableCell colSpan={13} className="py-6 text-center text-muted-foreground">
                  No runs match.{" "}
                  <Button
                    variant="link"
                    size="sm"
                    className="h-auto p-0"
                    onClick={() => {
                      setQuery("")
                      setRepo("all")
                      setStatus("all")
                    }}
                  >
                    Clear filters
                  </Button>
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </Frame>
      <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
        {shown.length > SHOWN && (
          <Button variant="outline" size="sm" onClick={() => setAll(!all)} data-testid="all-runs">
            {all ? `Show the newest ${SHOWN}` : `Show all ${shown.length} runs`}
          </Button>
        )}
        {shown.some((r) => r.sweep === "open" || r.sweep === "due") && (
          <span>* not swept yet, so more escaped defects may be found</span>
        )}
      </div>
    </Section>
  )
}
