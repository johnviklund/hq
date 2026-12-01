// The hq web server's JSON endpoints. Every write is JSON, which the server requires.

export type ThreadSummary = {
  id: string
  repo: string
  number: number
  status: "new" | "running" | "waiting" | "finished" | "cancelled" | "failed" | "stale"
  question: string | null
  wait_point: boolean
  active: boolean
}

export type Issue = { repo: string; number: number; title: string; url: string; column: string }

export async function getJSON<T>(path: string): Promise<T> {
  const res = await fetch(path)
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`)
  return res.json() as Promise<T>
}

export async function post(path: string, body: object): Promise<ThreadSummary> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
  const data = await res.json()
  if (!res.ok) throw new Error(data.error ?? `HTTP ${res.status}`)
  return data as ThreadSummary
}

/** `owner/repo#N` as the server's path, `owner/repo/N`. */
export function threadPath(id: string): string {
  return `/api/threads/${id.replace("#", "/")}`
}

export const isYes = (answer: string) => ["yes", "y"].includes(answer.trim().toLowerCase())
