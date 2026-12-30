# Live chat (sessions)

The page calls a live chat a session. A user talks to a factory's conductor (its spec seat over ACP): picks the factory, reads replies rendered as
safe Markdown while their own words stay literal, answers permission requests, and continues conductor in the same
session from a Start run card once a named issue is open and `ready-for-agent`.

## Sub-features
- `chat-factory` Home's factory switcher binds the session to that factory's folder.
- `chat-markdown` assistant replies render Markdown; raw HTML and `javascript:` links are not rendered.
- `chat-literal` the human's message keeps its literal text.
- `chat-start-gate` a Start run card only for an open, `ready-for-agent` issue of the chat's factory, rechecked on
  later turns.
- `chat-permission` a permission card waits for Allow or Reject in a session set to Ask each time. New sessions start in
  Auto-allow all unless Settings or `factories.yml` names another default.
- `chat-layout` the session's header holds the title, the `status` dot, Open in T3 Code, Cancel and Close; the composer bar
  holds the "Permissions" picker, `chat-backend` (T3 chats) and `chat-seat`. Each turn's tool calls fold into one
  `activity-group` line that counts failures; the stub ACP never fails a call, so a failed row needs a routed
  `/events` stream to show.
- `chat-close` `close-chat` in an idle session's header, or `close-session` on its `active-sessions` row, closes it:
  its ACP server process exits at once, it leaves `active-sessions` and the factory Overview's Sessions, and Activity
  lists it as `Closed`. A running turn answers 409. A new message in it opens it again on a new ACP server.
- `chat-start-run` Where the HQ does not require different vendors, Start run sends `conductor <issue URL>` as the chat's
  next turn, on the same ACP session (or T3 thread); the card settles as `Started`, with no button, across reloads. No `/api/threads` run starts.

## How to get to it (user POV)
- `Home` in the sidebar, or `New session` beside `Active sessions` (route `new`): `Factory` and `Permissions`
  pickers in the composer's bar, `Your message`, `Send message`.
- `Spec in session` on a No spec yet card (see [cards.md](cards.md)).

## Driving it with control
Preconditions: baseline. The stub agent replies `You said: <message>`; a message containing `permission` asks
for permission first.
- **Pick a factory.** `control open new`, `control click --role combobox --name Factory`,
  `control click --role option --name two --exact`.
- **Send.** `control fill --role textbox --name "Your message" --value "**bold** <img src=x>"`, then
  `control click --role button --name "Send message"` → route `chat/<id>`, status `idle`; the reply has a bold
  `bold` and the `<img>` as text; the user bubble shows `**bold**`.
- **Gate Start run.** In a chat in `inst`, send `look at #11` → no Start run card. Relabel #11 in
  `<scratch>/gh-seed.json` to `ready-for-agent`, send `anything else?` → `Start run for org/demo#11`.
- **Recheck at click.** Add `zero-human-merge` to #11 after the card appears and click Start run.
  The HQ rule blocks the command and leaves the card waiting. Remove that label and the same card works.
- **Permission.** In a chat started with `Permissions` set to `Ask each time`, send `needs permission` → a card
  with `Allow` and `Reject`;
  `control click --role button --name Allow` → `Answered: Allow`, no buttons.
- **Start run under the HQ's vendor rule.** The seeded HQ requires different vendors, so the same click says that a chat
  cannot pass that check yet, names the issue and the Queue of `inst`, and leaves the card waiting (HTTP 403, until
  #377). The chat still answers the next message. For the next step, set `different_vendors: false` in
  `<scratch>/work/hq-org/org.yml`.
- **Start the run.** `control click --role button --name "Start run" --exact` on the card → the route stays
  `chat/<id>`, the user bubble reads `conductor https://github.com/org/demo/issues/11`, the reply streams in the same
  chat, and the card turns `data-state="started"` with `Started: …` and no button, also after `control open chat/<id>`.
  `POST /api/chats/<id>/start {card}` again → 409; while a turn runs → 409 and the card stays waiting.
- **Confirm.** `/api/state` lists the chat with its factory and no new thread; `<scratch>/logs/acp.jsonl` shows
  the ACP server's cwd, the permission outcome and the `conductor` prompt on the chat's session; `<scratch>/logs/gh.jsonl` shows the issue lookups.
- All of it: `control ui chat --out DIR`.

## Gotchas
- Home's `Permissions` picker starts at the server's default, `Auto-allow all` unless Settings changed it: pick
  `Ask each time` before sending, or a permission request is auto-approved with no card.
- An issue of another factory's repo never gets a Start run card in this chat.
- A Queue row's Start run button is named `Start run on <ref>`; a card's is `Start run`: scope to the card.
- Queue Start run still start a separate run thread (`POST /api/threads`); only the chat card continues
  in the chat.
- A card's id (`start_…`) is the `messageId` of its `ACTIVITY_SNAPSHOT` in `/api/chats/<id>/events`.
- Once its turn ends, an answered permission card folds into the turn's collapsed `N tool call · 1 approval`
  group (test id `activity-group`): open it before asserting on the card.
