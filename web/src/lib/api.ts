// The hq web server's JSON endpoints. Every write is JSON, which the server requires.

export type StageKey = "spec" | "building" | "checking" | "waiting" | "review" | "merged" | "closed" | "stopped"

export type IssueSession = {
  id: string
  kind: "run" | "chat"
  title: string
  status: ThreadSummary["status"] | ChatSummary["status"]
  step?: string | null
  active: boolean
  question?: string | null
  backend?: "acp" | "t3"
  t3?: { threadId: string | null; url: string | null }
  started_at?: string | null
  updated_at?: string | null
}

export type PullRequestRef = {
  number: number
  url: string
  state: string
  draft: boolean
  merged: boolean
}

export type WorktreeRef = {
  path: string
}

export type ThreadSummary = {
  id: string
  repo: string
  number: number
  status: "new" | "running" | "waiting" | "finished" | "cancelled" | "failed" | "stale"
  step?: string | null
  question: string | null
  wait_point: boolean
  active: boolean
  factory: string | null
  /** When the session started and last moved, UTC ISO 8601; null when its log has no times. */
  started_at?: string | null
  updated_at?: string | null
  /** T3 Code thread id reported by an active external `hq conduct` run, when T3CODE_THREAD_ID was set. */
  t3_thread_id?: string | null
  /** Other sessions linked to the same issue, returned by GET /api/threads/<owner>/<repo>/<N>. */
  linked_sessions?: IssueSession[]
}

export type PermissionMode = "ask" | "auto-read" | "auto"

export type SeatInfo = { harness: string; model: string; vendor: string; effort: string }

export type Factory = {
  id: string
  name: string
  root: string
  active: boolean
  source?: string
  repos: string[]
  seat?: SeatInfo | null
}

/** Where live chats run: direct ACP, or T3 Code threads over its HTTP MCP endpoint. Never holds the token.
 * "off": T3 Code is configured, but its conversations are switched off (#397) and `notice` says so. */
export type ChatBackend = {
  backend: "acp" | "t3" | "off"
  notice?: string
  endpoint?: string
  open_mode?: "web" | "desktop"
  web_url?: string
  token_env?: string
  auth?: T3Auth
}

/** Whether hq web holds a T3 Code token: from the environment variable, or the OAuth sign-in stored in `file`. */
export type T3Auth = { signed_in: boolean; source: "env" | "oauth" | null; token_env: string; file: string }

export function formatBackend(b?: ChatBackend | null): string {
  if (b?.backend === "off") return "T3 Code conversations are off"
  if (!b || b.backend !== "t3") return "Direct ACP"
  return ["T3 Code", b.endpoint, b.open_mode].filter(Boolean).join(" · ")
}

/** Open a T3 Code link: a web link in a new tab, a t3-thread:// link in the desktop app. */
export function openT3(url: string, tab?: Window | null) {
  if (tab) tab.location.href = url
  else if (url.startsWith("t3-thread:")) window.location.href = url
  else window.open(url, "_blank", "noopener")
}

export type ChatSummary = {
  id: string
  factory: string
  title: string
  /** waiting: blocked on a permission card or T3 Code approval; closed: closed in hq web or settled in T3 Code. */
  status: "new" | "running" | "waiting" | "idle" | "closed" | "cancelled" | "failed"
  question?: string | null
  issue: string | null
  active: boolean
  seat?: SeatInfo | null
  permissions?: PermissionMode
  backend?: "acp" | "t3"
  t3?: { threadId: string | null; url: string | null }
  started_at?: string
  updated_at?: string
  /** Active external conductor run matched by T3CODE_THREAD_ID or linked issue, returned by GET /api/chats/<id>. */
  conductor_run?: ThreadSummary | null
  /** Other sessions linked to the same issue, returned by GET /api/chats/<id>. */
  linked_sessions?: IssueSession[]
}

export type State = {
  factories: Factory[]
  repos: string[]
  threads: ThreadSummary[]
  chats: ChatSummary[]
  /** Cached GitHub issue titles for visible sessions; populated on demand, never fetched by /api/state. */
  issue_titles?: Record<string, string>
  default_permissions?: PermissionMode
  chat_backend?: ChatBackend
}

export type ActivityIssueItem = {
  kind: "issue"
  id: string
  repo: string
  number: number
  issue: string
  issue_url: string
  factory: string | null
  title: string
  github_title: string | null
  stage: StageKey
  stage_label: string
  status: ThreadSummary["status"] | ChatSummary["status"]
  question: string | null
  active: boolean
  primary_session: IssueSession
  sessions: IssueSession[]
  pull_request: PullRequestRef | null
  pull_requests: PullRequestRef[]
  worktree: WorktreeRef | null
  started_at?: string | null
  updated_at?: string | null
}

export type ActivityChatItem = {
  kind: "chat"
  stage: StageKey
  stage_label: string
} & ChatSummary

export type ActivityItem = ActivityIssueItem | ActivityChatItem

export type ActivityCounts = {
  all: number
} & Record<StageKey, number>

export type ActivityPage = {
  items: ActivityItem[]
  total: number
  filtered_total: number
  offset: number
  limit: number
  has_more: boolean
  next_offset: number | null
  counts: ActivityCounts
  warnings?: string[]
  read_at?: string
}

/** The short word for a session's state, the same on every page that lists sessions. */
export const STATUS_WORD: Record<string, string> = {
  new: "Starting",
  running: "Running",
  waiting: "Waiting",
  idle: "Open",
  closed: "Closed",
  finished: "Finished",
  cancelled: "Cancelled",
  failed: "Failed",
  stale: "Stopped",
}

export function formatSeat(seat?: SeatInfo | null): string {
  if (!seat) return ""
  return [seat.harness || seat.vendor, seat.model, seat.effort].filter(Boolean).join(" · ")
}

export type Issue = { repo: string; number: number; title: string; url: string; column: string }

/** A `hq feed` or `hq queue` item: an issue or a pull request, with its open jflow run in the feed. */
export type FeedItem = Issue & {
  kind: "issue" | "pr"
  author?: string | null
  assignees?: string[]
  pulls?: number[]
  pull_requests?: PullRequestRef[]
  draft?: boolean
  order?: number | null
  factory?: string
  stage?: StageKey
  stage_label?: string
  sessions?: IssueSession[]
  worktree?: WorktreeRef | null
  run?: { stage: string | null; at: string | null; seat: string | null; check: Record<string, number> | null; reason: string | null } | null
}

export type Inbox = {
  person: string | null
  everyone: boolean
  runs: ThreadSummary[]
  chats?: ChatSummary[]
  items: FeedItem[]
  errors: string[]
  read_at?: string
}

export type ReviewStateKind = "merged" | "ready_for_review" | "in_progress" | "blocked" | "unknown"

export const REVIEW_STATE_LABELS: Record<ReviewStateKind, string> = {
  merged: "Merged",
  ready_for_review: "Ready for review",
  in_progress: "In progress",
  blocked: "Blocked",
  unknown: "Unknown",
}

export type ReviewStateItem = {
  schema_version: number
  target: {
    repo: string
    kind: "pr" | "issue"
    number: number
    pr: number | null
    issue: number | null
    linked_issues: number[]
    title: string | null
    url: string
  }
  state: ReviewStateKind
  releases_dependents: boolean
  pr_state: string
  head: {
    sha: string | null
    ref: string | null
    base_ref: string | null
    verified: boolean
    changed_during_read: boolean
    rechecks: number
    merged: boolean
    merged_at: string | null
  }
  receipt: {
    status: string
    n: number | null
    sha: string | null
    matches_head: boolean
    trusted: boolean | null
    independent: boolean | null
    clean: boolean
    reason: string | null
  }
  suites: {
    status: string
    recorded_sha: string | null
    matches_head: boolean | null
    required: { name: string; status: string }[]
  }
  checks: {
    status: string
    failing: string[]
    pending: string[]
    missing: string[]
    deferred: string[]
  }
  approvals: {
    status: string
    current: { user: string; commit_id: string | null }[]
    stale: { user: string; approved_sha: string | null; current_head: string | null }[]
  }
  holds: { kind: string; reason: string; label?: string; user?: string }[]
  board: {
    configured: boolean
    project: string | null
    status: string
    expected: string | null
    discrepancies: { kind: string; target: string; actual: string | null; expected: string | null; message: string }[]
    error: string | null
  }
  unverified: { code: string; area: string; name?: string; message: string }[]
  summary: string
}

export type ReviewStateList = {
  schema_version: number
  factory: { id: string; name: string; root: string }
  items: ReviewStateItem[]
  errors: string[]
  read_at?: string
}

export function matchReviewState(item: FeedItem, assessments: ReviewStateItem[]): ReviewStateItem | null {
  const repoLow = item.repo.toLowerCase()
  if (item.kind === "pr") {
    return assessments.find((a) => a.target.repo.toLowerCase() === repoLow && a.target.pr === item.number) ?? null
  }
  const pulls = new Set(item.pulls ?? [])
  return (
    assessments.find(
      (a) =>
        a.target.repo.toLowerCase() === repoLow &&
        ((a.target.pr !== null && pulls.has(a.target.pr)) || a.target.linked_issues.includes(item.number)),
    ) ?? null
  )
}

/** A factory's read-only views, in sidebar order. */
export const VIEWS = ["overview", "queue", "setup", "quality", "improvement", "settings"] as const
export type ViewName = (typeof VIEWS)[number]
export const VIEW_LABELS: Record<ViewName, string> = {
  overview: "Overview",
  queue: "Queue",
  setup: "Setup",
  quality: "Quality",
  improvement: "Improvement",
  settings: "Settings",
}

/** One factory view's JSON: the factory it is for, then the view's own fields. */
export type ViewData<T> = { factory: { id: string; name: string; root: string } } & T

export async function getJSON<T>(path: string): Promise<T> {
  const res = await fetch(path)
  if (!res.ok) {
    let message = `${path}: HTTP ${res.status}`
    try {
      const data = (await res.json()) as { error?: unknown }
      if (typeof data?.error === "string" && data.error.trim()) message = data.error
    } catch {
      // non-JSON error body keeps the status message
    }
    throw new Error(message)
  }
  return res.json() as Promise<T>
}

export class ApiError extends Error {
  status: number
  data: Record<string, unknown>

  constructor(message: string, status: number, data: Record<string, unknown>) {
    super(message)
    this.status = status
    this.data = data
  }
}

export async function post<T = ThreadSummary>(path: string, body: object): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
  const data = await res.json()
  if (!res.ok) throw new ApiError(data.error ?? `HTTP ${res.status}`, res.status, data)
  return data as T
}

/** Close a live chat between turns; the next message opens it again. */
export const closeChat = (id: string) => post<ChatSummary>(`/api/chats/${id}/close`, {})

/** A live chat's server path. */
export const chatPath = (id: string) => `/api/chats/${id}`

/** `owner/repo#N` as the server's path, `owner/repo/N`, in the named factory or the one the server picks. */
export function threadPath(id: string, factory?: string): string {
  return `/api/threads/${id.replace("#", "/")}${factory ? `?factory=${encodeURIComponent(factory)}` : ""}`
}

/** An endpoint under a server path, which may carry a query. */
export const under = (path: string, name: string) => path.replace(/(?=\?|$)/, `/${name}`)

export const isYes = (answer: string) => ["yes", "y"].includes(answer.trim().toLowerCase())

/** A conductor stop's question as its card heads it: the line after "The human decides:", without the pause sign. */
export function stopHeadline(question: string | null): string {
  const [, ask] = (question ?? "").split("The human decides:")
  const line = (ask ?? question ?? "").trim().split("\n")[0].replace(/^⏸️\s*/u, "").trim()
  return line || "The conductor waits for your answer"
}

/** Sessions waiting for the human right now, and the Mine Inbox count shared by the sidebar and document title. */
export const waitingThreads = (state: State) => state.threads.filter((t) => t.status === "waiting")
export const waitingChats = (state: State) => state.chats.filter((c) => c.status === "waiting")
export const mineInboxCount = (state: State, mine: Inbox | null) =>
  waitingThreads(state).length + waitingChats(state).length + (mine?.items.length ?? 0)
