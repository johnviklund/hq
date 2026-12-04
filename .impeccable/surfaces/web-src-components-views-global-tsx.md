---
version: 1
slug: "web-src-components-views-global-tsx"
primary_target: "web/src/components/views/global.tsx"
related_targets: []
---

# hq web Settings

Scope: the global Settings view (`#settings`): hq web's sessions defaults and backend with T3 Code sign-in, the
factories it serves, its server and its startup flags. Mode: Operate. Build path: code-led. Audience: the person
running hq web on their machine. Job: see how hq web is set up, change the default session permissions, and sign
in to T3 Code. Constraints: shadcn only (radix-nova, neutral, Geist); only the default permissions and the T3
sign-in are editable here; no server change; never show a token.

## Direction contract

THESIS: Settings uses the same grouped rows as a factory's Settings: Sessions first, then Factories, Server and
the startup flags that were set. Each row says what it is. It refuses the three tables of raw values, every
unset flag listed as "not set", and tables cut off on a phone.

OWN-WORLD: The established shadcn neutral world, matching the factory Settings: groups with a heading and one
line of help, each a bordered list of rows with the name, a key in small mono where one exists, a help line and
the control or value; paths in mono that wrap. Factories link to their own Settings.

STORY: The visitor checks or changes what new sessions may do, signs in to T3 Code when it is the backend, finds
a factory and opens its Settings, and reads where hq web serves and which flags it started with.

FIRST VIEWPORT: Header, a one-line intro, Sessions and Factories in a max-w-3xl column; on a phone each value
drops below its help.

FORM: Grouped like factory Settings, option 1 of 3 put to the user. seed: none (pinned) "Grouped like factory
Settings".

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance
