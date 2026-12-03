---
version: 1
slug: "web-src-components-views-home-tsx"
primary_target: "web/src/components/views/home.tsx"
related_targets: ["web/src/App.tsx"]
---

# hq web start page (Home)

Scope: the page hq web opens on (no hash, `#new`). Mode: Operate. Build path: code-led.
Audience: the person running one or more factories on this host. Job: start a session with a factory's
conductor, and see at once what waits on them. Constraints: shadcn (radix-nova, neutral, Geist) only;
"chat" is called "session" in every visible label; routes, API and ids unchanged.

## Direction contract

THESIS: The start page is a session composer with the person's queue under it, one reading column. It refuses
the dashboard of stat cards and the separate blank "New chat" page.

OWN-WORLD: The established shadcn neutral world: white ground, near-black primary, Geist, hairline borders,
radius 0.625rem. Components: InputGroup composer, Select, Item rows in one bordered list, Badge, Empty, Kbd.
Colour only for state: amber waiting, emerald finished.

STORY: The visitor sees who they can talk to, types, and lands in the new session. Below, sessions waiting
for their answer and GitHub items assigned to them, each one click from acting. Recent sessions close it.

FIRST VIEWPORT: Column max-w-3xl, left-aligned with the session page's composer. Heading "Start a session"
with one line of purpose; the composer (textarea, factory + permissions selects and the send button inside
its bottom bar) is the primary action. "Needs you" starts in the same viewport at 1440x900.

FORM: Composer-led start page, option 1 of 3 the user picked in the ask round. seed: none (pinned) "Keep using Shadcn
components" (the world) and "Session + what needs you" (the experience).

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance
