// The HQ's org.yml as read-only rows, shared by Global Settings and a factory's Settings. hq web never edits
// org.yml: a change to the HQ's policy is a commit in the HQ repo.
import type { ReactNode } from "react"

import { Badge } from "@/components/ui/badge"

/** org.yml's data rules and principles, by key. */
export type HqPolicy = Partial<Record<"jev" | "hosted_agents" | "different_vendors" | "zero_human_merge", boolean>>

/** What a factory's runs read from its HQ: the HQ checkout, its org.yml policy, owners, steering docs and vault names. */
export type HqContext = {
  repo: string | null
  path: string
  source: string | null
  head: string | null
  name: string
  factory: string | null
  policy: HqPolicy
  owners: string[]
  docs: Record<string, string>
  vault: string[]
}

const POLICY: { key: keyof HqPolicy; label: string; on: string; off: string }[] = [
  { key: "jev", label: "Jev", on: "Factories may let Jev pick lanes.", off: "No factory may turn on Jev." },
  {
    key: "hosted_agents",
    label: "Hosted agents",
    on: "Factories may run hosted agents.",
    off: "No factory may turn on hosted agents.",
  },
  {
    key: "different_vendors",
    label: "Different vendors",
    on: "The check seat never runs on the build seat's vendor, in every factory.",
    off: "Each factory decides whether check and build share a vendor.",
  },
  {
    key: "zero_human_merge",
    label: "Zero-human merge",
    on: "Work may merge with no human.",
    off: "Every merge waits for a human: hq refuses --zero-human-merge and issues with the zero-human-merge label.",
  },
]

const Mono = ({ children }: { children: ReactNode }) => (
  <span className="font-mono text-xs [overflow-wrap:anywhere]">{children}</span>
)

/** The HQ's policy, owners, docs and vault names, each a read-only row. */
export function HqPolicyRows({ hq }: { hq: Pick<HqContext, "policy" | "owners" | "docs" | "vault"> }) {
  const docs = Object.entries(hq.docs)
  return (
    <>
      {POLICY.map(({ key, label, on, off }) => (
        <li key={key} className="grid gap-x-6 gap-y-1 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center" data-testid="hq-policy">
          <div className="min-w-0 space-y-0.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">{label}</span>
              <code className="font-mono text-[11px] text-muted-foreground">{key}</code>
            </div>
            <p className="text-xs text-muted-foreground">{hq.policy[key] ? on : off}</p>
          </div>
          <Badge variant={hq.policy[key] ? "secondary" : "outline"} className="justify-self-start sm:justify-self-end">
            {hq.policy[key] ? "Allowed" : "Off"}
          </Badge>
        </li>
      ))}
      <li className="space-y-0.5 px-4 py-3" data-testid="hq-owners">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">HQ owners</span>
          <code className="font-mono text-[11px] text-muted-foreground">owners</code>
        </div>
        <p className="text-xs text-muted-foreground">
          {hq.owners.length ? (
            <>
              <Mono>{hq.owners.join(", ")}</Mono>. A factory's owners must be among them.
            </>
          ) : (
            "None listed, so a factory names its own owners."
          )}
        </p>
      </li>
      <li className="space-y-1 px-4 py-3" data-testid="hq-docs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">Steering docs</span>
          <code className="font-mono text-[11px] text-muted-foreground">docs</code>
        </div>
        <p className="text-xs text-muted-foreground">
          Rules only a model can follow, such as a brand voice. <code className="font-mono">hq context</code> prints
          them for every run.
        </p>
        {docs.length ? (
          <ul className="space-y-0.5">
            {docs.map(([name, path]) => (
              <li key={name} className="text-xs" data-testid="hq-doc">
                <span className="font-medium">{name}</span>{" "}
                <span className="text-muted-foreground">
                  <Mono>{path}</Mono>
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">None listed.</p>
        )}
      </li>
      <li className="space-y-0.5 px-4 py-3" data-testid="hq-vault">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">Vault entries</span>
          <code className="font-mono text-[11px] text-muted-foreground">vault</code>
        </div>
        <p className="text-xs text-muted-foreground">
          {hq.vault.length ? (
            <>
              <Mono>{hq.vault.join(", ")}</Mono>. Names only; org.yml never holds a value.
            </>
          ) : (
            "None listed."
          )}
        </p>
      </li>
    </>
  )
}
