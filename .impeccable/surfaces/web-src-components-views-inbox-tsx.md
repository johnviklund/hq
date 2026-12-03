---
version: 1
slug: "web-src-components-views-inbox-tsx"
primary_target: "web/src/components/views/inbox.tsx"
related_targets: []
---

# hq web Inbox

Scope: the Inbox view (`#inbox`). Mode: Operate. Build path: code-led.
Audience: the person running the factories; often several items wait at once. Job: work through everything that
waits on a person without leaving the page. Constraints: shadcn only (radix-nova, neutral, Geist); sessions, not
chats; routes and API unchanged; Home keeps its short "Needs you" list.

## Direction contract

THESIS: Inbox is a triage split view: what waits on you on the left, the selected item worked on the right. It
refuses a second flat list that only links away, and the old table.

OWN-WORLD: The established shadcn neutral world: white ground, hairline borders, Geist and Geist Mono for refs.
Left list rows are compact two-line items with an accent selection; the pane reuses the session timeline and
answer composer. Colour only for state: amber for answer-now.

STORY: The visitor sees three groups, Answer, Decide, Review, with counts; picks one (or presses J/K); answers a
waiting session in place, or specs or starts a run on an escalated issue, or opens a review.

FIRST VIEWPORT: Header with Mine/Everyone and Refresh. Below, full height: a list column with group
headings (22rem wide, 18rem at tablet width to leave the pane room), and the pane filling the rest,
the first item already open on desktop. Phone: list, then the item
with a back button.

FORM: Triage split view, option 1 of 3 put to the user. seed: none (pinned) "Triage split view" and "Spec in
session + Start run".

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance
