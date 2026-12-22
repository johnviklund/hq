// Verified review-state badge and warnings shared by Queue and Inbox (#320).
import { Badge } from "@/components/ui/badge"
import { REVIEW_STATE_LABELS, type ReviewStateItem } from "@/lib/api"
import { cn } from "@/lib/utils"

const STATE_CLASS: Record<ReviewStateItem["state"], string> = {
  ready_for_review: "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
  merged: "border-purple-500/40 bg-purple-500/10 text-purple-700 dark:text-purple-400",
  in_progress: "border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-400",
  blocked: "border-destructive/40 bg-destructive/10 text-destructive",
  unknown: "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400",
}

export function ReviewStateBadge({ assessment, className }: { assessment: ReviewStateItem; className?: string }) {
  return (
    <Badge
      variant="outline"
      data-testid="review-state-badge"
      data-review-state={assessment.state}
      className={cn("h-5 px-1.5 text-[11px] font-medium", STATE_CLASS[assessment.state], className)}
    >
      {REVIEW_STATE_LABELS[assessment.state] ?? assessment.state}
    </Badge>
  )
}

export function ReviewStateWarnings({ assessment, compact = false }: { assessment: ReviewStateItem; compact?: boolean }) {
  const holds = assessment.holds ?? []
  const unverified = assessment.unverified ?? []
  const discrepancies = assessment.board?.discrepancies ?? []
  const staleApprovals = assessment.approvals?.stale ?? []
  if (!holds.length && !unverified.length && !discrepancies.length && !staleApprovals.length) return null

  const maxItems = compact ? 2 : 10
  return (
    <div className="space-y-0.5 text-xs" data-testid="review-state-warnings">
      {holds.slice(0, maxItems).map((h, idx) => (
        <p key={`hold-${idx}`} className="text-destructive" data-testid="review-state-warning">
          Hold: {h.reason}
        </p>
      ))}
      {unverified.slice(0, maxItems).map((u, idx) => (
        <p key={`unv-${idx}`} className="text-amber-700 dark:text-amber-400" data-testid="review-state-warning">
          Unverified ({u.area}): {u.message}
        </p>
      ))}
      {discrepancies.slice(0, maxItems).map((d, idx) => (
        <p key={`board-${idx}`} className="text-amber-700 dark:text-amber-400" data-testid="review-state-board-warning">
          Board mismatch: {d.message}
        </p>
      ))}
      {staleApprovals.slice(0, maxItems).map((a, idx) => (
        <p key={`stale-${idx}`} className="text-muted-foreground" data-testid="review-state-stale-approval">
          Stale approval by {a.user} on {(a.approved_sha ?? "").slice(0, 7)} (head {(a.current_head ?? "").slice(0, 7)})
        </p>
      ))}
    </div>
  )
}
