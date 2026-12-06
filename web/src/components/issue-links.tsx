// Compact unified stage badge, secondary session/PR chips, and worktree controls shared by Activity and Queue.
import * as React from "react"

import { Badge } from "@/components/ui/badge"
import { openT3, post, threadPath, type ChatBackend, type IssueSession, type PullRequestRef, type StageKey, type WorktreeRef } from "@/lib/api"
import { copyText, sessionShortLabel, STAGE_LABELS } from "@/lib/sessions"
import { cn } from "@/lib/utils"
import { CheckIcon, CopyIcon, ExternalLinkIcon, FolderGit2Icon, GitPullRequestIcon, MessageSquareIcon, TerminalIcon } from "lucide-react"

const STAGE_STYLE: Record<StageKey, string> = {
  waiting: "border-amber-500/30 bg-amber-500/15 text-amber-700 dark:text-amber-400",
  building: "border-sky-500/30 bg-sky-500/15 text-sky-700 dark:text-sky-400",
  checking: "border-sky-500/30 bg-sky-500/15 text-sky-700 dark:text-sky-400",
  spec: "border-violet-500/30 bg-violet-500/15 text-violet-700 dark:text-violet-400",
  review: "border-teal-500/30 bg-teal-500/15 text-teal-700 dark:text-teal-400",
  merged: "border-emerald-500/30 bg-emerald-500/15 text-emerald-700 dark:text-emerald-400",
  closed: "border-border bg-muted/60 text-muted-foreground",
  stopped: "border-border bg-muted/60 text-muted-foreground",
}

export function StageBadge({ stage, label }: { stage: StageKey; label?: string }) {
  return (
    <Badge
      variant="outline"
      data-testid="stage-badge"
      data-stage={stage}
      className={cn("h-5 shrink-0 px-1.5 text-[11px] font-medium", STAGE_STYLE[stage])}
    >
      {label ?? STAGE_LABELS[stage]}
    </Badge>
  )
}

const CHIP =
  "inline-flex items-center gap-1 whitespace-nowrap rounded-md border bg-background px-1.5 py-0.5 text-[11px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"

export function SessionChip({ session, onOpen }: { session: IssueSession; onOpen: (id: string) => void }) {
  const Icon = session.kind === "run" ? TerminalIcon : MessageSquareIcon
  return (
    <button
      type="button"
      data-testid="session-link"
      data-session-id={session.id}
      title={sessionShortLabel(session)}
      onClick={() => onOpen(session.id)}
      className={cn(CHIP, "max-w-48")}
    >
      <Icon className="size-3 shrink-0" />
      <span className="truncate">{sessionShortLabel(session)}</span>
    </button>
  )
}

export function PullRequestChip({ pr }: { pr: PullRequestRef }) {
  return (
    <a
      href={pr.url}
      target="_blank"
      rel="noopener noreferrer"
      data-testid="pr-link"
      className={CHIP}
    >
      <GitPullRequestIcon className="size-3 shrink-0" />
      <span>
        PR #{pr.number}
        {pr.merged ? " merged" : pr.draft ? " draft" : ""}
      </span>
      <ExternalLinkIcon className="size-2.5 shrink-0 opacity-70" aria-hidden />
    </a>
  )
}

export function WorktreeLinks({
  issueId,
  factory,
  worktree,
  backend,
  onError,
}: {
  issueId: string
  factory?: string | null
  worktree: WorktreeRef | null | undefined
  backend?: ChatBackend
  onError?: (msg: string) => void
}) {
  const [copied, setCopied] = React.useState(false)
  const [opening, setOpening] = React.useState(false)
  const timerRef = React.useRef<number | null>(null)
  React.useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    }
  }, [])
  if (!worktree) return null
  const isT3 = backend?.backend === "t3"
  const copy = async () => {
    await copyText(worktree.path)
    setCopied(true)
    if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    timerRef.current = window.setTimeout(() => setCopied(false), 1800)
  }
  const openWorktreeInT3 = async () => {
    setOpening(true)
    const tab = backend?.open_mode === "desktop" ? null : window.open("about:blank", "_blank")
    if (tab) tab.opener = null
    try {
      const found = await post<{ url: string }>(`${threadPath(issueId)}/t3`, factory ? { factory } : {})
      openT3(found.url, tab)
    } catch (e) {
      tab?.close()
      onError?.((e as Error).message)
    } finally {
      setOpening(false)
    }
  }
  if (isT3) {
    return (
      <span className="inline-flex flex-wrap items-center gap-1" data-testid="worktree-links" data-worktree-path={worktree.path}>
        <button
          type="button"
          data-testid="worktree-open"
          disabled={opening}
          aria-label={`Open worktree in T3 Code for ${issueId}`}
          title={`Open ${worktree.path} in T3 Code`}
          onClick={() => void openWorktreeInT3()}
          className={CHIP}
        >
          <FolderGit2Icon className="size-3 shrink-0" />
          <span>{opening ? "Opening…" : "Worktree in T3"}</span>
          <ExternalLinkIcon className="size-2.5 shrink-0 opacity-70" aria-hidden />
        </button>
        <button
          type="button"
          data-testid="worktree-copy"
          aria-label={`Copy worktree path for ${issueId}`}
          title={`Copy path: ${worktree.path}`}
          onClick={() => void copy()}
          className={CHIP}
        >
          {copied ? <CheckIcon className="size-3 shrink-0 text-emerald-600" /> : <CopyIcon className="size-3 shrink-0" />}
          <span>{copied ? "Copied" : "Copy path"}</span>
        </button>
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1" data-testid="worktree-links" data-worktree-path={worktree.path}>
      <button
        type="button"
        data-testid="worktree-copy"
        aria-label={`Copy worktree path for ${issueId}`}
        title={`Copy worktree path: ${worktree.path}`}
        onClick={() => void copy()}
        className={CHIP}
      >
        <FolderGit2Icon className="size-3 shrink-0" />
        <span>{copied ? "Copied path" : "Worktree · Copy path"}</span>
        {copied ? <CheckIcon className="size-3 shrink-0 text-emerald-600" /> : <CopyIcon className="size-3 shrink-0 opacity-70" />}
      </button>
    </span>
  )
}
