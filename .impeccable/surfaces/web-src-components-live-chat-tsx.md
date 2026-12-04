---
version: 1
slug: "web-src-components-live-chat-tsx"
primary_target: "web/src/components/live-chat.tsx"
related_targets: []
---

# hq web session thread

Scope: an open live session (`#chat/<id>`, `LiveChat` in `live-chat.tsx`) and the shared timeline (`Chat` in
`chat.tsx`), which issue runs and Inbox sessions also use. Mode: Operate. Build path: code-led. Audience: the
person running hq web, talking to a factory's conductor to write a spec or triage an issue, often while a turn
runs. Job: read long agent replies, see what the agent did and whether anything failed, answer permission and
Start run cards, change the session's permissions, cancel, and send the next message. Constraints: shadcn only
(radix-nova, neutral, Geist); no server change; the verify-hq selectors stay (`status`, `chat-seat`,
`chat-backend`, `open-in-t3`, the "Permissions" combobox, `data-role`, `data-kind`, `activity-group`).

## Direction contract

THESIS: The thread reads like a working document. The reader's turns are quiet tinted blocks, the agent's replies
run the full column with no avatar, and each turn's tool calls fold into one muted line that names failures. The
header holds only the title, a status dot and the session's actions; the session's settings live in the composer
bar, as on Home. It refuses heavy black bubbles, a bordered card per tool call repeating "completed", and a
header that overlaps itself on a phone.

OWN-WORLD: The established shadcn neutral world of the rest of hq web: a max-w-3xl column, muted fills, small
muted meta text, destructive red only for failures, amber only for waiting.

STORY: The visitor scrolls a long spec conversation, opens a turn's tool calls to see what was read or run and
spots the failed one, answers a card, switches permissions from the composer bar, and sends the next message.

FIRST VIEWPORT: Header with title and status, the latest turns, and the composer pinned at the bottom with
permissions, backend and seat.

FORM: Reading column, option 1 of 3 put to the user. seed: none (pinned) "Reading column" in the established "shadcn only (radix-nova, neutral, Geist)" world.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance
