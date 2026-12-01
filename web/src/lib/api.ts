// The hq web server's JSON endpoints. Every write is JSON, which the server requires.

export type ThreadSummary = {
  id: string
  repo: string
  number: number
  status: "new" | "running" | "waiting" | "finished" | "cancelled" | "failed" | "stale"
  question: string | null
  wait_point: boolean
  active: boolean
  factory: string | null
}

export type PermissionMode = "ask" | "auto-read" | "auto"

export type SeatInfo = { harness: string; model: string; vendor: string; effort: string }

export type Factory = { id: string; name: string; root: string; active: boolean; repos: string[]; seat?: SeatInfo | null }

export type ChatSummary = {
  id: string
  factory: string
  title: string
  status: "new" | "running" | "idle" | "cancelled" | "failed"
  issue: string | null
  active: boolean
  seat?: SeatInfo | null
  permissions?: PermissionMode
}

export type State = {
  factories: Factory[]
  repos: string[]
  threads: ThreadSummary[]
  chats: ChatSummary[]
  default_permissions?: PermissionMode
}

export function formatSeat(seat?: SeatInfo | null): string {
  if (!seat) return ""
  return [seat.harness || seat.vendor, seat.model, seat.effort].filter(Boolean).join(" · ")
}

export type Issue = { repo: string; number: number; title: string; url: string; column: string }

export async function getJSON<T>(path: string): Promise<T> {
  const res = await fetch(path)
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`)
  return res.json() as Promise<T>
}

export async function post<T = ThreadSummary>(path: string, body: object): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
  const data = await res.json()
  if (!res.ok) throw new Error(data.error ?? `HTTP ${res.status}`)
  return data as T
}

/** A live chat's server path. */
export const chatPath = (id: string) => `/api/chats/${id}`

/** `owner/repo#N` as the server's path, `owner/repo/N`. */
export function threadPath(id: string): string {
  return `/api/threads/${id.replace("#", "/")}`
}

export const isYes = (answer: string) => ["yes", "y"].includes(answer.trim().toLowerCase())
