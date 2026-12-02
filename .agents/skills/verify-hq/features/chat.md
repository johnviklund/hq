# Live chat

A user chats with a factory's conductor (its spec seat over ACP): picks the factory, reads replies rendered as
safe Markdown while their own words stay literal, answers permission requests, and starts a run from a Start
run card once a named issue is open and `ready-for-agent`.

## Sub-features
- `chat-factory` the New chat factory switcher binds the chat to that factory's folder.
- `chat-markdown` assistant replies render Markdown; raw HTML and `javascript:` links are not rendered.
- `chat-literal` the human's message keeps its literal text.
- `chat-start-gate` a Start run card only for an open, `ready-for-agent` issue of the chat's factory, rechecked on
  later turns.
- `chat-permission` a permission card waits for Allow or Reject.

## How to get to it (user POV)
- `New chat` in the sidebar (route `new`): `Factory` picker, `Permissions` picker, `Your message`.
- `Spec in chat` on a No spec yet card (see [cards.md](cards.md)).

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
- **Permission.** Send `needs permission` → a card with `Allow` and `Reject`;
  `control click --role button --name Allow` → `Answered: Allow`, no buttons.
- **Start the run.** `control click --role button --name "Start run" --exact` on the card → route `org/demo/11`.
- **Confirm.** `/api/state` lists the chat with its factory; `<scratch>/logs/acp.jsonl` shows the ACP server's
  cwd and the permission outcome; `<scratch>/logs/gh.jsonl` shows the issue lookups.
- All of it: `control ui chat --out DIR`.

## Gotchas
- An issue of another factory's repo never gets a Start run card in this chat.
- The sidebar's Start run button and a card's Start run button share a name: scope to the card.
- Once its turn ends, an answered permission card folds into the turn's collapsed `N tool call · 1 approval`
  group (test id `activity-group`): open it before asserting on the card.
