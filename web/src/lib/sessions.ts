// Shared session priority, unified stage resolution, and clipboard helpers used by Activity, Queue, Sidebar, and headers.
import { STATUS_WORD, type ChatSummary, type FeedItem, type IssueSession, type PullRequestRef, type StageKey, type ThreadSummary } from "@/lib/api"

export const STAGE_LABELS: Record<StageKey, string> = {
  spec: "Spec",
  building: "Building",
  checking: "Checking",
  waiting: "Waiting on you",
  review: "In review",
  merged: "Merged",
  closed: "Closed",
  stopped: "Stopped",
}

export const STAGE_ORDER: StageKey[] = ["waiting", "spec", "building", "checking", "review", "merged", "closed", "stopped"]

export function parseTs(raw?: string | null): number {
  if (!raw) return -1
  const ms = Date.parse(raw)
  return Number.isNaN(ms) ? -1 : ms
}

function priorityTier(s: IssueSession): number {
  if (s.status === "waiting") return 0
  if (s.status === "running" || s.status === "new" || s.active) return 1
  return 2
}

/** Sort sessions linked to one issue: waiting first (run over chat), then running (run over chat),
 * else whichever session moved last. Mirrors Python's `session_priority_key`. */
export function sortIssueSessions(sessions: IssueSession[]): IssueSession[] {
  return [...sessions].sort((a, b) => {
    const ta = priorityTier(a)
    const tb = priorityTier(b)
    if (ta !== tb) return ta - tb
    if (ta < 2) {
      const kindDiff = Number(a.kind !== "run") - Number(b.kind !== "run")
      if (kindDiff !== 0) return kindDiff
      const tsDiff = parseTs(b.updated_at) - parseTs(a.updated_at)
      if (tsDiff !== 0) return tsDiff
      return a.id.localeCompare(b.id)
    }
    const tsDiff = parseTs(b.updated_at) - parseTs(a.updated_at)
    if (tsDiff !== 0) return tsDiff
    const openDiff = Number(a.status !== "idle") - Number(b.status !== "idle")
    if (openDiff !== 0) return openDiff
    const kindDiff = Number(a.kind !== "run") - Number(b.kind !== "run")
    if (kindDiff !== 0) return kindDiff
    return a.id.localeCompare(b.id)
  })
}

export function threadToSession(t: ThreadSummary): IssueSession {
  return {
    id: t.id,
    kind: "run",
    title: "Conductor run",
    status: t.status,
    step: t.step ?? null,
    active: t.active,
    question: t.question,
    started_at: t.started_at ?? null,
    updated_at: t.updated_at ?? null,
  }
}

export function chatToSession(c: ChatSummary): IssueSession {
  return {
    id: c.id,
    kind: "chat",
    title: c.title || c.id,
    status: c.status,
    active: c.active,
    question: c.question ?? null,
    backend: c.backend,
    t3: c.t3,
    started_at: c.started_at ?? null,
    updated_at: c.updated_at ?? null,
  }
}

/** Live unified stage for a Queue item combining GitHub/PR/column state with live `/api/state` sessions.
 * Mirrors Python's `resolve_issue_stage`. */
export function resolveQueueStage(item: FeedItem, sessions: IssueSession[], gate: boolean): StageKey {
  if (item.kind === "pr") {
    if (gate) return "waiting"
    return item.draft ? "building" : "review"
  }
  const run = sessions.find((s) => s.kind === "run")
  const chats = sessions.filter((s) => s.kind === "chat")
  const prs: PullRequestRef[] =
    item.pull_requests ??
    (item.pulls ?? []).map((n) => ({
      number: n,
      url: `https://github.com/${item.repo}/pull/${n}`,
      state: "open",
      draft: item.column !== "Review",
      merged: false,
    }))
  if (sessions.some((s) => s.status === "waiting")) return "waiting"
  if (run && (run.active || run.status === "new" || run.status === "running")) {
    const step = (run.step ?? "").toLowerCase()
    if (step === "check") return "checking"
    if (step === "spec") return "spec"
    return "building"
  }
  if (chats.some((c) => c.active || c.status === "new" || c.status === "running")) return "spec"
  if (prs.some((p) => p.merged)) return "merged"
  const hasOpenReadyPr = prs.some((p) => p.state === "open" && !p.draft)
  const hasOpenDraftPr = prs.some((p) => p.state === "open" && p.draft)
  if (hasOpenReadyPr || item.column === "Review") return "review"
  if (gate) return "waiting"
  if (hasOpenDraftPr) {
    if ((item.run?.stage ?? "").toLowerCase() === "check") return "checking"
    return "building"
  }
  if (run && ["failed", "cancelled", "stale"].includes(run.status) && !prs.some((p) => p.state === "open" || p.merged)) {
    return "stopped"
  }
  const cstage = (item.run?.stage ?? "").toLowerCase()
  if (cstage === "check") return "checking"
  if (cstage === "build" || cstage === "fix" || cstage === "done") return "building"
  if (item.column === "In Progress") return "building"
  if (sessions.length > 0) {
    const primary = sessions[0]
    if (primary.kind === "chat" && primary.status === "idle") return "spec"
    if (run && run.status === "finished") return "review"
    if (primary.kind === "chat" && ["cancelled", "failed"].includes(primary.status)) return "stopped"
  }
  return "spec"
}

export function sessionShortLabel(s: IssueSession): string {
  const base = s.kind === "run" ? "Conductor run" : s.title || "Spec session"
  const word = STATUS_WORD[s.status] ?? s.status
  return `${base} (${word})`
}

export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // Fall back to a hidden textarea when clipboard permission is unavailable on HTTP.
  }
  try {
    const el = document.createElement("textarea")
    el.value = text
    el.setAttribute("readonly", "")
    el.style.position = "fixed"
    el.style.opacity = "0"
    document.body.appendChild(el)
    el.select()
    const ok = document.execCommand("copy")
    document.body.removeChild(el)
    return ok
  } catch {
    return false
  }
}
