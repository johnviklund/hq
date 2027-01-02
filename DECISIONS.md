# Decisions (team-wide)

Newest first. Decisions about one business go in that business's repo. Change a decision with a new entry that links the old one; don't edit history.

## 2027-01-02 — hq web refuses a repo in two factories, and a session follows its factory's repos
- **By:** John, passed on in coordinator finding F-71ede490a6e2 on #393
- **What:**
  - **One factory, one HQ:** a repo belongs to exactly one of each, and settings that say otherwise are invalid.
  - **hq web stops:** while two factories that it serves hold the same repo, all of hq web stops. The reason names the repo and both factories.
  - **A moved repo:** a run or a chat on an issue shows as one only while its factory connects the repo. A run keeps its owner and goes on, also while it does not show.
- **Why:** keeping two factories' sessions on one repo apart took rules on every page, for a setup that is not valid. The stop alone is not enough. When a repo moves while hq web runs, no duplicate is left, and the new factory's pages could read the old one's run with its question and history.
- **Rejected:** grouping sessions by factory and issue, which #393 first built and then took back. Exceptions for a run's own owner. Moving a run to the new factory.
- **Limit:** one duplicate takes down hq web for every factory. Settings cannot save during a stop, so the repair is an edit of `hq.yml` by hand. A run that is withheld can be answered only after the repo is back in its factory, and until then the new factory cannot start that issue. Finding and refusing a duplicate in every command stays with #369.
- **See:** #369, [DESIGN.md](DESIGN.md#ui) and the recovery steps in [README.md](README.md#when-a-repo-is-in-two-factories-or-has-moved). Changes [2027-01-01 — A run keeps the owner it started with](#2027-01-01--a-run-keeps-the-owner-it-started-with), which left the factory of a repo open.

## 2027-01-02 — T3 Code conversations are off in hq web until #397
- **By:** John, in a comment on #393
- **What:** while T3 Code is configured, hq web shows, starts, opens and reads no T3 Code conversation, and makes no request to T3 Code. Each place that would says so in one sentence. This is a known, temporary limitation, and #397 ends it.
- **Why:** T3 Code's thread list does not say which worktree a thread works in, so hq web cannot tell in every case whose conversation it is about to show or use. Each rule added in #393 left another way in.
- **Still works:** T3 Code itself, conductor in T3 Code threads, factories and runs, Queue, Brain and direct chats. To use direct chats in hq web, remove the T3 Code setting and restart it.
- **Rejected:** the rule that one factory on a host is enough to know the owner, and exceptions to it. An exception of any kind for a run's own owner. A setting that turns conversations on. Starting a direct chat in place of a T3 Code one, because hq web never changes a configured chat provider on its own.
- **See:** #397 and [DESIGN.md](DESIGN.md#ui). Pauses [2026-12-02 — `hq web` can run live chats as T3 Code threads, and opens runs in T3 Code](#2026-12-02--hq-web-can-run-live-chats-as-t3-code-threads-and-opens-runs-in-t3-code).

## 2027-01-01 — A run keeps the owner it started with
- **By:** John, in the spec for #393
- **What:**
  - **One record, one reader:** a run's own record says which factory and HQ started it, also after pruning. The new field `hq_id` identifies an HQ without a GitHub remote. Every command and hq web ask the same function.
  - **Never changed:** a later launch keeps the recorded owner. A run that another factory or HQ started, or whose record cannot be read, is refused and left as it is.
  - **Unknown stays unknown:** a run without a provable owner may go on where no HQ is registered, and is never turned into an owned one. On a host with registered HQs it is refused, and its finished history can only be read.
  - **One live decision in hq web:** one function says whether a run may be shown or used. It reads the record at that moment, also in the checkout the run began in when the repo is mapped to another clone since. It decides about runs, not conversations: see [2027-01-02](#2027-01-02--t3-code-conversations-are-off-in-hq-web-until-397).
  - **No repository-wide prune:** setting up a worktree no longer runs `git worktree prune`.
- **Why:** a launch overwrote the record of whoever started the run, pruning deleted it, and setting up one issue could delete another's. #385 needs to know whose a finished run was.
- **Rejected:** taking over an unknown run, or guessing its owner from `hq.yml` `repos`. Using `hq_id` to open a vault.
- **Limit:** a standalone factory without a GitHub remote is known by its folder alone, so its runs are always unknown, and a host with registered HQs refuses to continue them. Which factory a repo belongs to stays with #369.
- **See:** [DESIGN.md](DESIGN.md#every-run-keeps-its-owner). Follows [2026-12-31 — One launch of an issue runs at a time](#2026-12-31--one-launch-of-an-issue-runs-at-a-time-on-a-host-and-a-failed-launch-is-undone).

## 2026-12-31 — One launch of an issue runs at a time on a host, and a failed launch is undone
- **By:** John, in the spec for #386
- **What:**
  - **One exclusive lock:** the launch lock moves from each clone's git folder to hq's state folder, one file per repo and issue. A second launch is refused at once. Conductor holds the lock too, so it outlives a killed hq.
  - **Undo:** until conductor starts, hq keeps every file it changes and puts them all back when any step fails, also the end of a local checkout's confirmation.
  - **hq web:** a run or an answer shows in the thread only once conductor has started.
- **Why:** a failed launch could end a confirmation, delete a waiting run's grant or lower its saved ceiling. The old lock was shared, so two launches of one issue could overwrite each other. Two clones did not share it at all.
- **Rejected:** a journal that survives a killed hq or a power cut, and a lock across hosts. A list of who owns a run, which belongs to #369.
- **Limit:** a chat's Start run takes no lock until #377. A waiting worktree that someone moved out of hq's folder is not seen from another clone.
- **See:** [DESIGN.md](DESIGN.md#one-launch-at-a-time-and-a-failed-one-is-undone). Follows [2026-12-30 — One reading says which repo a checkout is](#2026-12-30--one-reading-says-which-repo-a-checkout-is-and-a-person-confirms-a-local-one-before-the-vault-uses-it).

## 2026-12-31 — Every reader of the scores index says whether it can be trusted, and only a current one decides
- **By:** John, in the spec for #312
- **What:**
  - **One answer:** `hq scores`, the scorecard, trials, `hq improve` and hq web Quality all show `current`, `outdated` or `unknown` from one offline function in `cli/hq_engine/score_index.py`.
  - **One refresh at a time:** a lock covers the whole refresh. A failed or killed one keeps the last good index and leaves a record of the attempt. The index and that record share one ID, so no reader takes one refresh's result for another's.
  - **Only `current` decides:** trial verdicts, lesson retirement and proposals from repeated failures or escaped defects wait for a current index. `hq scores scorecard --check` exits 2 when the page matches an index that is not current. `--parity-only` keeps the plain comparison.
  - **Unknown use is not disuse:** no lesson is retired while a recent lookup names a lesson by an opaque ID, or does not say what it returned. The same holds when a source was left out because the factory's audience may not see it.
  - **The whole factory or no decision:** an index or live read that leaves out one of the factory's sources, by name or through `.hq/scores-repos.txt`, decides nothing. Neither does an index with a named checkout that hq does not track for changes. A checkout under a repo's name that hq cannot identify stops the refresh.
  - **Own repos only:** a source that is neither the factory's own nor in `hq.yml` `repos` stops the refresh. `.hq/scores-repos.txt` and named repos no longer switch that check off.
  - **A gone diff is not a fault:** HTTP 404 for one old run's diff leaves its Slop blank. Every other error still stops the refresh.
- **Why:** an old, partial or failed index looked the same as a fresh one, and trials and lesson retirement acted on it. JFlow now logs lesson IDs instead of paths, so lessons in use looked unused. Two refreshes at once could damage the file or put older results over newer ones. One deleted commit stopped every refresh of hq.
- **Rejected:** a daemon or a second database, since a lock and a status file are enough. Asking GitHub during a check, which must work offline. Resolving opaque IDs through JFlow's local map, which is a later step. A new list of who owns a repo, since #369 will replace the one membership test.
- **Limit:** a GitHub source is only as fresh as the last refresh, and no reader says that it changed since. `hq scores` in a factory without an index now exits 1 and points to `hq scores index` or `hq scores --live`. An index from before this change reads `unknown` until the next refresh.
- **See:** [DESIGN.md](DESIGN.md#scoreboard)

## 2026-12-30 — One reading says which repo a checkout is, and a person confirms a local one before the vault uses it
- **By:** John, in the spec for #375
- **What:**
  - **One answer:** a checkout has a known GitHub origin, is a local checkout, or is refused. Credentials, HQ rules, the choice of a checkout and `own_repo` use the same answer from `cli/hq_engine/identity.py`.
  - **git reads its config, hq looks at the files:** hq asks git for the fetch URL, and before that refuses a pipe, a broken link, a locked file or a missing `include.path`. git itself passes over most of these or waits for ever.
  - **Confirmed once:** a factory or an unregistered HQ without a GitHub origin needs `hq vault confirm-local` before a lookup, a store or a grant that names an entry. The confirmation holds for that one folder. A lookup, a store or a grant by a GitHub origin ends it for good. Looking ends nothing, and a copy never ends the original's.
  - **One write in an HQ checkout:** the command leaves its token in an unregistered HQ's git folder, or in the folder itself when it has none. Until now no command wrote to an HQ checkout.
- **Why:** a damaged or half-read config looked like a repo without a remote, so hq used the keys stored under the folder's path, or the origin of the repo around it. A path says nothing about what is in the folder.
- **Rejected:** a config parser of hq's own, which would differ from git's. The first commit, the path or the `paths:` entry as proof, since a copy has them all. Moving existing entries by itself: values stored under a path stay there and work once the checkout is confirmed.
- **Limit:** files that may be absent leave no trace when they go, so such a checkout is asked about, not refused. A program that runs as the same user can still answer in a terminal of its own. An unregistered HQ without a GitHub origin that is named by a linked worktree now has the scope and the vault names of its main checkout, so values stored under the worktree's folder must be stored again. A run sees a remote that is added while it works only at its next start (#369).
- **See:** Closes the gap left by [2026-12-28 — One module reads every settings file](#2026-12-28--one-module-reads-every-settings-file-and-a-test-compares-the-rest-of-hq-with-a-list). Details are in [DESIGN.md](DESIGN.md#which-repo-a-checkout-is).

## 2026-12-29 — hq hands a run the vendor rule it checked, and a chat starts no run under that rule
- **By:** John, in the last correction for #368
- **What:** when the HQ requires different vendors and nothing above the worktree says so, conductor gets a `$JFLOW_CONFIG` of hq's own that does. A chat's Start run answers 403 under such an HQ, even with a `roster.yml`, a `$JFLOW_CONFIG` or a worktree. hq web no longer reads the runs back before it answers after a repair.
- **Why:** jflow reads the worktree's settings again at every step, so an agent could turn the rule off after hq's check. A chat hands its run no settings at all. Reading the runs back made every request wait on one stuck folder.
- **Limit:** #377 brings the chat's start back. Until #358, a repair or a newly shared repo can repeat one notification about a waiting run in a repo that two HQs share.
- **See:** Changes [2026-12-29 — hq judges a new run by its real worktree](#2026-12-29--hq-judges-a-new-run-by-its-real-worktree-and-does-not-predict-it), where a chat could start with a `roster.yml`, a `$JFLOW_CONFIG` or a worktree. Details are in [DESIGN.md](DESIGN.md#the-hq).

## 2026-12-29 — hq judges a new run by its real worktree, and does not predict it
- **By:** John, in the reduced spec for #368
- **What:**
  - **No prediction:** hq no longer reads a new run's `.jflow/config.json` from git objects. The launch makes the worktree and judges the files in it. An earlier check refuses only what is wrong for certain, and says `target worktree not checked`.
  - **One answer waits:** jflow's `different_vendors`, when the HQ requires different vendors and nothing above the worktree sets the key. A chat's Start run refuses then, and names the Start run button in Queue.
  - **Links:** a `.jflow/config.json` that leads out of its worktree is refused before it is opened, on new and resumed runs.
  - **Git variables:** `hq`, `brain.py` and `overview_page.py` each drop the 12 variables that point git at another repo, once, when they start.
- **Why:** the second reader disagreed with what `git worktree add` makes three times, and each fix added more of git to hq. An inherited `GIT_DIR` passed the check of one git call and misled the next, because each helper had a filter of its own.
- **Rejected:** a better predictor. It has to repeat git's rules for refs, links and checkout filters to be right.
- **Limit:** a late refusal can leave a worktree, a branch and, after `hq wake`, a claim. #377 moves that check before the claim and gives the chat a checked worktree.
- **See:** Extends [2026-12-28 — One module reads every settings file](#2026-12-28--one-module-reads-every-settings-file-and-a-test-compares-the-rest-of-hq-with-a-list). The rule is "Verify what you execute" in [DESIGN.md](DESIGN.md#the-hq).

## 2026-12-28 — One module reads every settings file, and a test compares the rest of hq with a list
- **By:** John, in the replaced spec for #368
- **What:**
  - **One layer:** `cli/hq_engine/settings.py` decodes and checks the eight settings families. A command gets checked values or a refusal, and a report gets the errors and the valid keys. `tests/settings_manifest.yml` names every caller and every other YAML or JSON parser in `cli/`, and a test compares the two. It sees the usual ways to call a parser, not every one. Issue #376 has the known gaps.
  - **Blank files:** a blank or comment-only `hq.yml` or `org.yml` is broken, and no longer counts as one without rules. JSON has no comments, so a comment there is a fault too. A blank optional file still keeps its defaults, unless a flag or a variable names it.
  - **Values:** a wrong type or shape stops the command in every key hq uses, not only in the keys that decide who may do what. A path with an unknown `~user` or a NUL byte is one.
  - **Launch:** conductor's installed `different_vendors` is held to the HQ's rule even when a `--config` leaves the key out. A config path that cannot be read denies the launch with 403 and leaves hq web up. A resumed run ignores a `$JFLOW_CONFIG` it was not started with.
  - **Review policy:** a `done_policy` that cannot be used makes the review state `unknown`. No default and no other branch takes its place.
  - **Two narrow guards:** a nightly dream does not open a brain that lies in or links into the checkout of a factory that failed. The checks of who owns a checkout do not start git on a `.git/config` that is a pipe, and give git a time limit. Other git calls have neither guard.
- **Why:** three rounds fixed single callers, and each review found another caller that read the same file its own way. Going on with the dream past a locked factory also let another factory's `brain:` reach the locked one's brain, which stopping the batch had prevented before.
- **Rejected:** Stopping the whole nightly dream on one broken factory, since the healthy ones would lose their dreams. A ban on every brain outside its factory is #359's to decide.
- **Limit:** hq web still stops as a whole on any fault it depends on, and is repaired outside its own page. Only the merge of #365 ends that. Which repo an odd checkout belongs to, such as one with `include.path` or a branch that points nowhere, is left to the issue "Never guess which repo a checkout belongs to". `hq vault set` still cannot see a change made between its last check and the store.
- **See:** Changes [2026-12-27 — A config file hq cannot read stops what depends on it](#2026-12-27--a-config-file-hq-cannot-read-stops-what-depends-on-it-and-is-never-taken-for-an-absent-one), where a comment-only file kept its defaults and only rule values were checked.

## 2026-12-27 — A config file hq cannot read stops what depends on it, and is never taken for an absent one
- **By:** John, in the spec for #368
- **What:**
  - **Absent:** a config file is absent only when nothing has its name and its nearest existing folder is a real one. An absent, blank or comment-only optional file keeps its defaults.
  - **Rule 1, settings:** a file that is locked, broken, not a regular file, not a map, or has a key twice or a rule value that is not valid stops each command that uses it. A file that does not count for the command, such as a vendor file when the HQ has no vendor rule, is not opened. Reports such as `hq check all` list the fault and go on.
  - **Rule 2, ownership:** `factories.yml`, the HQs on the host, `paths:` and git data are read the same way. An empty `hqs:` or `retired_scopes:` counts as a registry, and null is refused. A registered HQ whose only path is a symlink or a linked worktree stops the factories it may own. Damaged git data never counts as no git.
  - **Rule 3, hq web:** it stops as a whole on any fault in what it serves, lists or depends on, a missing factory of another HQ included. A start fails, and a running server answers 503 until someone repairs the cause outside hq web.
  - **Vault:** `hq vault set` checks again after it reads the value. The checkouts, their git remotes and first commits, and the entry's owner must be the same, even when a new scope is valid. The rules may have changed but must allow the write, and the final rules decide which vendor file counts.
  - **Nightly dream:** a factory hq cannot read is named and fails the run, and the others still dream.
- **Why:** hq took a broken file for an empty one, so a factory ran without its HQ's rules. pathlib raises on a denied path in Python 3.9 and calls it missing in 3.14, so the same host crashed on one and ran on without the rules on the other. A value typed after a remote or a grant had changed was stored in the wrong scope.
- **Rejected:** hq web blocking only the broken factory. A run does not record its owner yet, so hq web cannot know which runs in a shared repo to hide. That needs #369 and #365.
- **Limit:** hq web is less available for now. One missing or broken factory takes the whole console down, and Settings cannot repair it. This ends when #365 lands. Until #369 and #365 merge, do not register another HQ on a real host. `hq vault set` cannot see a change made between its last check and the store.
- **See:** Extends [2026-12-26 — One host registers several HQs](#2026-12-26--one-host-registers-several-hqs-under-hqs-each-pinned-to-its-own-repo-and-vault-scope).

## 2026-12-26 — One host registers several HQs under `hqs:`, each pinned to its own repo and vault scope
- **By:** John, in the spec for #357 and a yes to its approach
- **What:**
  - **Registry:** `factories.yml` gains `hqs:`, a list of HQs with an id, path, GitHub repo, root commit and vault scope. `hq:` still picks the default HQ, and an HQ in both counts once. Each `org.yml` stays the only list of an HQ's factories, and `factories:` and `brains:` stay retired.
  - **Commands:** `hq org list`, `register`, `update` and `unregister` are the only writers. Reading never changes the file. Each takes `--json`, and a refusal gives a stable reason and the next step.
  - **Ids:** an HQ is `org-<hash>` and a factory is `<repo name>-<hash>`, made from the repo and never from a display name or an order. Numbered ids such as `studio-2` are gone, so a link that used one stops working. A short name such as `studio` works only for a factory hq web serves, while no other served factory has it.
  - **Ownership:** the one HQ that lists a factory sets its rules, whichever HQ `hq:` names. Two HQs that list one factory stop it. A factory nobody lists stops while a registered HQ cannot be read, because that HQ may own it.
  - **Credentials:** a vault scope follows a move or a changed remote only when the root commit is unchanged, the old checkout is gone and the owner names both the id and the scope. A copy, a reused path, a claimed remote or rewritten history gets nothing. `unregister` keeps the id and scope in `retired_scopes:` so no other HQ can take them.
  - **hq web:** it serves the default HQ's factories and standalone ones. Every other HQ's factories are listed in Settings and nothing more until #358 binds sessions and actions to an HQ.
- **Why:** hq web made ids from display names and discovery order, so two factories named `Studio` swapped targets when the order changed. A local HQ's credentials were stored under its path, so a move lost them and another HQ at that path inherited them. A factory only a second HQ listed ran as standalone, without that HQ's rules.
- **Limit:** a host that registers nothing works as before, without these checks. A write by `hq org` or Settings drops comments from `factories.yml`. A missing HQ also stops standalone factories until it is restored or unregistered.
- **See:** Extends [2026-12-12 — An HQ is its own repo with `org.yml`](#2026-12-12--an-hq-is-its-own-repo-with-orgyml-upstream-brains-and-the-host-factory-list-are-retired), which gave a host one HQ, and keeps to [2026-12-03 — One host first](#2026-12-03--one-host-first-hq-web-later-switches-between-hosts-so-work-for-one-host-must-not-block-several).

## 2026-12-22 — Builder attribution readiness (#346) is removed
- **By:** John
- **What:** PR #347 is reverted: `cli/attribution.py`, `hq check readiness` `--measure-attribution`, `--attribution-preview` and `--authorize-attribution`, and `hq conduct` `--builder-fallback` and `--approve-builder-fallback` are gone. Conductor's own attribution probe before each build stays, and so does its move to the seat's named fallback.
- **Why:** #346 measured, priced and cached a fault with one known cause: Claude Code's sandbox drops the git hook setting. johnviklund/conductor#63 fixes that cause, so Claude passes. Conductor still probes before every build and falls back without a build prompt if another client ever fails. 1,828 lines and 1,186 lines of tests to forecast it do not pay for themselves.
- **Limit:** `hq conduct` no longer masks secret patterns in conductor's plain output and stderr, which came with the same change. Event records are still masked.
- **See:** [memory/conductor-claude-builder-commits-unattributed.md](memory/conductor-claude-builder-commits-unattributed.md).

## 2026-12-22 — Seats: Opus 5.6 replaces Opus 5.5; Opus keeps the build seat
- **By:** John
- **What:** `roster.yml` build is `claude-opus-5-6` high with fallback `gemini-4-neon` high, and the spec seat's fallback is `claude-opus-5-6` high. Gemini still writes specs and `gpt-6.1-sol` still checks. Opus 5.5 stays in the Claude Code harness list and `prices.yml`, because past runs are costed with it.
- **Why:** John wants Opus to build. It held the seat, but across 15 issues it never got to: Claude Code's sandbox replaces the git variable conductor used for its commit hook, so Claude failed 18 of 18 attribution probes and Gemini built instead. That is a conductor bug, not a reason to change the seat, and johnviklund/conductor#63 fixes it by also setting the hook in a way the sandbox keeps.
- **Limit:** needs conductor#63 installed. Without it, Claude still fails the probe and builds fall back to Gemini.
- **See:** Updates the models in [2026-11-28 — jflow seats: Gemini specs, Opus builds, Sol checks, in every repo](#2026-11-28--jflow-seats-gemini-specs-opus-builds-sol-checks-in-every-repo).

## 2026-12-12 — Vaults: names in config, values in the Secret Service, one scope per run
- **By:** John, in the spec for #284, which approved `secret-tool` as the backend
- **What:**
  - **Names:** the HQ keeps `org.yml` `vault`. A factory names its own entries in `hq.yml` `vault` and each connected repo's in `repo_vaults`. `hq check all` refuses inline values, bad names, duplicates and unconnected repos without repeating a value.
  - **Values:** `secret-tool` stores each value under the full scope of the level that names it, so siblings with the same name keep separate values. `hq vault set` reads the value from stdin.
  - **Runs:** `hq conduct` and hq web write a run's names to a record under `~/.local/state/hq/vault/runs/` and pass conductor only its id in `$HQ_VAULT_RUN`. Grants come from the HQ checkout and the factory's main checkout, never the run's branch. A launch replaces the worktree's earlier record and the record goes when conductor exits.
  - **Use:** `hq vault run NAME -- TOOL` checks every name and looks up every value before it starts the tool, and adds the values to the tool's environment alone. A run cannot pass `--root`, `--hq` or `--repo`, and cannot set values.
- **Why:** an HQ could list vault names, but no tool could get a credential, and factory config took inline values and repos that were not connected. A run needs its own credentials without a model, conductor or sibling run seeing them.
- **Limit:** same-user software can read the keyring or unset `$HQ_VAULT_RUN`; OS account isolation is out of scope.
- **See:** Builds on [2026-12-12 — An HQ is its own repo with `org.yml`](#2026-12-12--an-hq-is-its-own-repo-with-orgyml-upstream-brains-and-the-host-factory-list-are-retired).

## 2026-12-12 — The hq factory's brain is a submodule at `hq/brain/`; `env_paths` is retired
- **By:** John, in the spec for #285, which approved deleting `env_paths`
- **What:**
  - **Submodule:** hq's `brain/` is a git submodule of the private `johnviklund/hq-brain`, with its full history, `branch = main` and `ignore = all`. `hq.yml` sets `brain: brain`. hq never bumps the pointer: `brain/` follows hq-brain's `main`, and `git status` in hq stays clean when the brain moves on. hq-brain keeps its issues, pull requests, `scripts/`, `evals/`, `tests/`, `skills/` and `systemd/`, and dream still opens its brain pull requests there.
  - **Retired:** `hq.yml` `env_paths` fails `hq check all` with a migration message, and `hq brain` never reads `$HQ_BRAIN` or `../hq-brain`. The one-time carry-over of `~/.local/state/hq-brain/dream.json` is deleted. A run's linked worktree, which has no submodule checkout, uses its main checkout's `brain/`.
  - **Bookmarks:** the hq factory keeps its bookmark file, named for its main checkout. `brain.py dream` counts another checkout of the brain's own GitHub repo, such as the old `~/hq-brain` clone still mapped as `johnviklund/hq-brain`, and a session started through a symlink into the brain, as the brain itself. Without that, 280 old brain sessions came back as new items under `johnviklund/hq-brain`.
  - **Repo memory:** a `brain/` submodule is the factory's brain, not a repo brain, so dream writes hq's own memory notes to `hq/memory/`, never into `brain/memory/`.
- **Why:** every other factory keeps its brain in `brain/` (#268), but the hq factory found its brain through `env_paths`. hq is public and hq-brain is private: the brain holds 78 full-text third-party sources and a person's preferences page, so its files and history must stay out of hq's tree. A plain nested folder also made hq's own sessions count as the brain's, and dream then found 0 new items where it should have found 5.
- **See:** Updates [2026-12-11 — HQ, factories and repos are separate containers](#2026-12-11--hq-factories-and-repos-are-separate-containers-factory-brains-live-in-brain-and-dream-per-factory), which kept `~/hq-brain` until this change.

## 2026-12-12 — A connected repo may keep its own brain in `brain/`; brain commands read one repo, never a sibling
- **By:** John, in the spec for #282 and his yes to its approach
- **What:**
  - **Repo brains:** a connected repo may hold `brain/` with `raw/`, `wiki/index.md`, `wiki/log.md`, `memory/`, `MEMORY.md` and `MEMORY_ARCHIVE.md`, found by convention with no `hq.yml` key. `hq brain init --repo <repo>` creates it and moves the repo's top-level `memory/`, `MEMORY.md` and `MEMORY_ARCHIVE.md` in, adding `../` to the index files' links that point outside `memory/`. It refuses a non-empty `brain/`. Repos without one keep top-level `memory/`, and hq reads both.
  - **`--repo`:** `hq brain` `init`, `add`, `check`, `fetch`, `search`, `read` and `dream` take `--repo` as `owner/name`, a short name or a path. In a connected repo's checkout or worktree that is not the factory's own, they work for that repo without it.
  - **Sibling isolation:** recall returns the factory brain's `wiki/` and the requesting repo's own pages, never a sibling's and never the factory brain's `memory/`. Factory-root search without `--repo` reads the factory brain alone. Read for a repo refuses a sibling's ref. `hq conduct` warms only the factory brain and the target repo. Each repo checkout or worktree gets its own index folder under `~/.cache/hq/repos/`, outside the repo, and a command in a worktree reads that worktree's pages.
  - **Dream:** each analyzer chunk and pruner call holds one repo's items. Memory notes go to `brain/memory/` and `brain/MEMORY.md` in a repo with a repo brain, checked with `brain.py check`. `hq brain dream --repo <repo>` dreams that repo alone into its own `brain/` with its own bookmark file, and a lesson it finds lands in that repo brain's `wiki/lessons/`. Factory lessons come only from a factory-wide dream, behind a `dream/*` branch and pull request.
- **Why:** research about a repo's own subject, such as a client, had no home but the factory brain, where sibling repos could read it and where it stayed behind when the repo moved or closed. Recall and search read every connected repo's `memory/` together, and dream mixed sibling repos in one prompt.
- **See:** Builds on [2026-12-11 — HQ, factories and repos are separate containers](#2026-12-11--hq-factories-and-repos-are-separate-containers-factory-brains-live-in-brain-and-dream-per-factory). `memory.remember`, `memory.compact` and `brain` ingest in j-skills still write top-level `memory/`; moving hq's own `memory/` is #285.

## 2026-12-12 — An HQ is its own repo with `org.yml`; upstream brains and the host factory list are retired
- **By:** John, in the spec for #283
- **What:**
  - **The HQ repo:** an HQ is a git repo whose `org.yml` holds `schema_version: 1`, `name`, `factories` as `owner/name`, the data rules `jev` and `hosted_agents`, the principles `different_vendors` and `zero_human_merge`, and optional `owners`, `docs` and `vault` entry names. It has no brain. `hq org init` scaffolds one and `hq org check` validates it.
  - **Host pointers stay local:** each host finds its HQ checkout through `--hq`, `$HQ_ORG` or `hq:` in `~/.config/hq/factories.yml`, and factory checkouts through `paths:` there or beside the HQ checkout.
  - **Factories keep HQ rules:** a factory joins an HQ with `hq.yml` `hq: owner/name` or by being listed. `hq check all`, `hq context`, `hq conduct`, `hq route --suggest` and hq web run launch refuse a mismatched HQ, an unlisted factory, a loosened data rule or principle, and owners the HQ lacks. Runs record the resolved HQ in `<git-dir>/jflow/<N>/hq-context.json` and never write to the HQ checkout.
  - **One factory list:** hq web and `hq brain dream --all-factories` read the factories from `org.yml`.
  - **Retired:** `hq.yml` `upstream_brains` and `factories.yml` `brains:` and `factories:` fail with migration errors. The #198 upstream mirror, search and recall layers and their hq web UI are deleted. `hq check all` only warns about a leftover `factories:`, because it names other factories, not the one being checked.
- **Why:** the container decision for #268 ruled out reading another factory's brain and split config into HQ, factory and repo. The factory list lived on one machine in `factories.yml`, so no other host or reviewer could see which factories an organization runs or what rules they share.
- **See:** Updates [2026-12-11 — HQ, factories and repos are separate containers](#2026-12-11--hq-factories-and-repos-are-separate-containers-factory-brains-live-in-brain-and-dream-per-factory) and replaces [2026-12-04 — A factory reads read-only upstream brains; `hq brain` runs brain.py](#2026-12-04--a-factory-reads-read-only-upstream-brains-hq-brain-runs-brainpy). Vault backends are #284; passing HQ docs into headless step prompts is a conductor follow-up.

## 2026-12-11 — The hq engine ships brain.py; hq never runs a brain's `scripts/brain.py`
- **By:** John, in the spec for #286
- **What:** `cli/hq_engine/brain.py` installs with the `hq` package. `hq brain`, `hq learn` and `hq improve` run `--brain-script`, then `$HQ_BRAIN_SCRIPT`, then that bundled copy, and ignore any `scripts/brain.py` in a factory or upstream brain. A missing override still fails before writing. The copy comes from `johnviklund/hq-brain` `main` at 51b5ebb, after PR #142, with hq's Ruff fixes applied. Until #285 moves hq-brain onto it, a change to hq-brain's `scripts/brain.py` must be ported here by hand.
- **Why:** once factories stop reading each other's brains (#283), a factory made with `hq brain init` had no `brain.py` unless someone set `$HQ_BRAIN_SCRIPT`, and per-brain copies drift. `tests/test_recall.py` and `tests/test_improve.py` skipped 28 tests without a sibling hq-brain checkout; they now always run.
- **See:** Updates [2026-12-04 — A factory reads read-only upstream brains; `hq brain` runs brain.py](#2026-12-04--a-factory-reads-read-only-upstream-brains-hq-brain-runs-brainpy).

## 2026-12-11 — HQ, factories and repos are separate containers; factory brains live in `brain/` and dream per factory
- **By:** John, in the spec for #268
- **What:**
  - **Three containers:** an HQ, its factories and their repos are separate containers. Config, steering docs and knowledge flow down only, never sideways between factories or between repos. Moving knowledge up happens only through a reviewed pull request.
  - **Factory brain in the factory repo:** each factory keeps its brain in a `brain/` folder of its own repo, scaffolded by `hq brain init`, which writes `brain/raw/`, `brain/wiki/index.md` and `brain/wiki/log.md` and adds `brain: brain` to `hq.yml` while keeping comments and key order.
  - **Per-factory nightly dreaming:** `hq brain dream` keeps one bookmark file per factory under `~/.local/state/hq/dream/` instead of sharing `~/.local/state/hq-brain/dream.json`, and carries the old file over once for the hq factory. `hq brain dream --all-factories` loops over every factory in `~/.config/hq/factories.yml`, skips factories without a brain, and continues past failures. `systemd/hq-dream.{service,timer}` runs it nightly with `--open-prs`.
  - **Dream models in `hq.yml`:** an optional `dream:` block with `writer` and `pruner` `harness`, `model` and `effort` sets the flags `hq brain dream` passes to `brain.py`, validated by `hq check all` and editable in `hq web` Settings.
- **Why:** Starting a second factory had no bootstrap command, and the single `hq-brain-dream.timer` shared one `dream.json` bookmark file whose pruning wiped bookmarks for any repo not in the current call. Keeping each factory's brain inside its own repo and isolating dream bookmarks prevents cross-factory data leakage and duplicate dreaming.
- **See:** Updates [2026-12-04 — A factory reads read-only upstream brains; `hq brain` runs brain.py](#2026-12-04--a-factory-reads-read-only-upstream-brains-hq-brain-runs-brainpy). `upstream_brains` and the hq factory's `~/hq-brain` checkout stay supported until #283 and #285 land; repo brains (#282), vaults (#284) and engine-bundled `brain.py` (#286) follow.

## 2026-12-07 — `hq` runs read `roster.yml` directly through `JFLOW_CONFIG`
- **By:** John, in the spec for #238
- **What:** When an instance has `roster.yml`, `hq conduct` and `hq web` run launch generate a full runtime jflow config from `roster.yml` and `hq.yml` inside `<worktree-git-dir>/jflow/<N>/` and pass it through `JFLOW_CONFIG`, overriding any stale `.jflow/config.json` or inherited `JFLOW_CONFIG`. `hq context` writes the same config outside any tracked git tree and outputs `jflow_config` for `jflow spec --repo --config`. Pinned builder challenger trials keep precedence for `build` and `check` across reruns while building on the repo's full roster config. `hq web` drops the `hq seats sync` reminder from save responses, Setup alerts and pull request bodies. `hq check seats` still guards the instance's own `.jflow/config.json`, and `hq seats sync` stays available as an optional fallback for standalone `jflow` runs.
- **Why:** Changing a seat in `roster.yml` previously required running `hq seats sync` and committing `.jflow/config.json` in every connected repo. Any skipped repo silently ran the old seat, as happened across four repos after PR #237.
- **See:** Updates [2026-11-28 — One roster sets every connected repo's jflow seats](#2026-11-28--one-roster-sets-every-connected-repos-jflow-seats).

## 2026-12-05 — The check-seat replay gate is coarse: at most 5 fewer defects, at most 2 clean-run false alarms
- **By:** John, in the spec for #200
- **What:** a check seat passes on one full replay when all 19 groups are graded, the 3 clean runs raise at most 2 false alarms between them, and it finds at most 5 fewer of the 36 seed defects than the incumbent, and at least 1 when the incumbent found any. The 30-percent cost trade-off is gone; `hq benchmark` still prints check minutes and tokens. `benchmarks/incumbent.json` stays on `results/2026-11-08`. The manual replay for a j-skills `check.md` edit now applies only to edits that change checker behavior: checking steps, verdict rules, defect criteria or what a checker reads.
- **Why:** #168 ran the unchanged incumbent twice more. It found 19 and 12 of 36 defects, flipped 9 of 36 defects between runs, and raised 1 false alarm, while the judge flipped none. The old gate failed the incumbent's own second run. Averaging several runs costs about 150 check minutes each, too much on subscriptions. `gpt-6.2-sol:high`, with 12 false alarms, still fails.
- **See:** Updates [2026-11-27 — A check seat changes only after a replay benchmark passes](#2026-11-27--a-check-seat-changes-only-after-a-replay-benchmark-passes).

## 2026-12-05 — `hq check web` keeps hq web in step with the CLI
- **By:** John, in the spec for #208
- **What:** `hq check web` reads each config schema's keys and two CLI contracts from the code that
  validates them, and fails on any key `cli/hq_web/` or its `web/src/` page does not name, unless
  `cli/web_parity.yml` lists it as `permanent` or `deferred` with a reason. `--base <Base>` at `jflow done`
  turns new deferred entries and unfollowed validator or view changes into a ready-to-paste Backlog issue.
- **Why:** PR #204 and PR #211 each changed config that hq web shows, and nothing noticed until a later
  issue. `hq.yml` `people` and the `Retrieval` table are still missing, so they start as `deferred`.
- **How:** keys come from the Python source by `ast`, never by running it, and the web side is a word
  match in the mapped pages, so the check needs no Node.

## 2026-12-05 — Track per-step token cost index and validate new builder models with automatic fixed-horizon challenger trials
- **By:** John, after reviewing `hq-brain` evidence and a Claude Fable 5.2 architectural critique
- **What:**
  - **Per-step usage and cost index:** lift `PRODUCT.md`'s rule against dollar cost. `jflow` run records accept optional per-step token counts for `input`, `cached_input` and `output`, plus `active_seconds`, `lane`, `harness` and `selection_policy`, captured by `conductor` from headless CLI outputs. `hq scores` computes whole-loop API-equivalent cost across build, fix and resulting check steps at read time from a dated per-instance price table. Live provider billing integration stays out of scope.
  - **Automatic fixed-horizon challenger trials:** `roster.yml` gains a `pool` of eligible models so adding a model starts a trial with no manual setup. One challenger runs at a time on one in three eligible `jflow`-lane runs via a pure hash of the trial and issue id, pinned for the run, with the checker held fixed and effort taken from the lane. `jflow-plus-review` and zero-human-merge stay on the incumbent. After a fixed horizon of about 20 challenger runs, or earlier on a check-cap hit, human rejection or confirmed escaped defect, quality must hold within two standard errors and whole-loop cost breaks ties. `hq` opens a `roster.yml` change with the comparison table for human approval.
  - **Checkers stay replay-gated:** live metrics reward a weak checker with fewer fix rounds and lower cost, so checkers still pass `benchmarks/` before serving live traffic.
- **Why:** static seats sent 104 of 113 finished runs to `claude-opus-5.5` medium for build and 91 of 113 to `gpt-6.1-sol` high for check, leaving no comparative data when new or cheaper models arrive, and zero runs currently log tokens. API-based instances pay per token, and on subscriptions API-equivalent whole-loop cost measures rate-limit burn across retries.
- **Alternatives considered:**
  - **Live Thompson Sampling bandit per role and lane:** rejected at current volume. At about 28 runs a week with fix rounds averaging 1.58 and SD 1.17, detecting a 0.5 fix-round gap needs about 86 runs per arm, so a 10 percent exploration floor takes about 30 weeks while models ship every 3 to 4 weeks. Reading machine-local `.hq/scores.db` to route also breaks CI determinism and moves seats without a commit. Revisit only at hundreds of runs per slice per model cycle.
  - **Static seats with manual before-and-after swaps:** rejected because manual switches confound model differences with skill, repo and retrieval changes over time.
- **See:** lifts the dollar-cost bullet in `PRODUCT.md` "Not building"; pairs with `#200` for multi-vendor checker certification and `hq-brain` `wiki/research/token-cost-and-replay.md` and `noise-in-self-improvement-loops.md`.

## 2026-12-04 — `hq brain recall` is jflow's knowledge provider
- **By:** John, in the spec for #207
- **What:** `hq seats sync` writes `"knowledge": {"command": ["hq", "brain", "recall"]}` when `hq.yml`
  sets a brain. Recall answers `jflow.py recall` from the factory, repo and upstream layers, with a spec's
  person preferences first through `hq.yml` `people`. `hq conduct` warms the indexes, and sandboxed
  steps read them read-only. `hq scores` compares runs by retrieval state.
- **Why:** jflow shipped recall, but no hq repo named a provider, so lessons never reached a step, and
  nothing could show whether they cut corrections per change.
- **How:** brain.py cannot change in this run, so recall warms through one `brain.py search` and reads
  `.hq/brain.db` itself with SQLite `mode=ro&immutable=1`.

## 2026-12-04 — The factory Overview clamps its purpose to three lines
- **By:** John, asking for a polish of the factory Overview
- **What:** the purpose, `PRODUCT.md`'s first paragraph, shows three lines with Show more and Show less, and
  its inline Markdown reads as text: `code` as code, bold and emphasis, a web link as a link, and a link into
  the repo as its plain label, since hq web has no page for it. Focus on a hidden link opens the paragraph.
- **Why:** hq's own purpose runs to fifteen lines of raw Markdown, which pushed Needs you, Sessions and the
  facts box below the fold and showed brackets and backticks as literal text.

## 2026-12-04 — A factory reads read-only upstream brains; `hq brain` runs brain.py
- **By:** John, approving the approach on #198
- **What:** each factory keeps one read-write brain, `hq.yml` `brain`, and may opt in to read-only
  upstream brains with `hq.yml` `upstream_brains`. A plain name there comes from `brains:` in
  `~/.config/hq/factories.yml`; an entry with a `/` is a path from the factory root. `hq brain` and
  `hq learn` run `scripts/brain.py` instead of hq's own copy, so `hq brain add` writes the front matter
  hq-brain CI checks. Search labels each hit `factory`, `repo` or `upstream:<name>`, gives 60 percent
  of `--limit` to local hits and 40 percent to upstream brains, and backfills. `hq brain index`,
  `.hq/hq-index.db` and `$HQ_CODE_DIRS` are gone, and connected repos come from `hq.yml` `repos`.
- **Why:** a new factory, such as a business factory, needs its own domain brain and the host's
  engineering lessons and human preferences, without leaking its private data upstream. hq's copy of
  the brain logic had drifted: its `type`, `added-by` and `added` fields failed hq-brain CI.
- **How:** brain.py writes its index and lock file into the folder it searches, and hq may not change
  brain.py in this run. So hq searches a copy of each upstream brain's pages in `~/.cache/hq/upstream/`,
  and the upstream checkout and its `.hq/projects.yml` are never touched or read for repos.
- **Alternatives considered:** a hosted memory server; letting brain.py index upstream brains in
  place, which writes into them; merging every brain into one index, which mixes private data.
- **Changes:** the 2026-11-28 entry on `hq.yml` settings, where `env_paths` also gated `$HQ_CODE_DIRS`, which
  is no longer read.

## 2026-12-04 — `hq web` factory Improvement is one page: lessons, then decisions by day
- **By:** John, in a design session on `hq web`
- **What:** a factory's Improvement has no tabs:
  - **Lessons:** each `wiki/lessons/` page shows its title, summary, date, and an "In a skill" badge when its
    front matter names `promoted-to`, otherwise its status. Opened, it shows the page as rendered Markdown,
    through the same safe renderer as chat replies, and the skill it went into.
  - **Decisions:** `scores/decisions.jsonl` as a log grouped by day. Each row has the local time, the issue
    linked to GitHub, Approved or "Answered A", the stop it answered, and the full reason.

  The server's `lessons()` now also returns each page's `summary`, `created`, `status` and `promoted-to`, and
  drops the page's own title heading from the text. The view moved to `views/improvement.tsx`.
- **Why:** the old page hid half its content behind tabs. Lessons opened as raw Markdown in a pre block.
  Decisions were an 8-column table of ISO timestamps that cut every reason off, and on a phone it showed only
  the date and repo columns. John picked "One page, two sections".
- **Alternatives considered:** keeping the tabs and fixing each, or grouping decisions by issue.

## 2026-12-04 — `hq web` sessions read as one column, with tool calls folded per turn
- **By:** John, in a design session on `hq web`
- **What:** an open session reads like a working document:
  - The human's turns are tinted blocks. The agent's replies run the full column with no avatar.
  - Each turn's tool calls fold into one muted line that counts them and names failures. Open, they are
    compact rows. Only a failed row is red and shows its status, and a turn with a failure opens by itself.
    A cancelled or interrupted call reads as stopped, not failed.
  - The header keeps the title, a status dot, Open in T3 Code and Cancel. The permission picker, the
    backend and the seat move to the composer bar, as on Home. On a phone the header no longer overlaps
    itself, and the seat truncates.
  - Issue runs and Inbox sessions share the same timeline. Their step headers count failed tool calls the
    same way.

  There is no server change.
- **Why:** on the live instance, a 36-call spec session showed a bordered card per tool call, each saying
  "completed", while its one failure barely stood out. The user's turns were heavy black bubbles, every reply
  carried a bot avatar, and the phone header overlapped. John picked "Reading column".
- **Alternatives considered:** refined bubbles with the header extras in a menu, or a right-hand details rail.

## 2026-12-04 — `hq web` Settings uses the grouped rows of factory Settings
- **By:** John, in a design session on `hq web`
- **What:** the console-wide Settings page uses the same groups and rows as a factory's Settings. Each row has
  a label, its key where there is one, and one line on what it does:
  - **Sessions:** the default session permissions, saved to `factories.yml` and used at once. It says when a
    `--chat-permissions` flag resets them at each start. Also the backend (direct ACP or T3 Code) and, for
    T3 Code, the endpoint, where Open in T3 Code goes, and sign-in with where the token is stored.
  - **Factories:** each factory with its root, where it came from, an Active badge, and a link to its Settings.
    Skipped `factories.yml` entries are listed too.
  - **Server:** the bind address, allowed hosts and the factories file.
  - **Conductor and session flags:** only the flags that were set, or one line saying none were.

  The rows `Group` and `Setting` are now shared from `config-forms.tsx`. There is no server change.
- **Why:** the old page was a stack of key/value tables that never said what a value meant or where it came
  from. It was the one Settings page that did not match the others. John picked "Grouped like factory Settings".
- **Alternatives considered:** polishing the tables as they are, or splitting the page into tabs.

## 2026-12-04 — `hq web` factory Settings is a grouped form that says what each setting does
- **By:** John, in a design session on `hq web`
- **What:** a factory's Settings is one always-editable `hq.yml` form in plain-language groups:
  - **Factory:** the name.
  - **Repos:** each repo with its local checkout, or why none was found.
  - **Escalation:** the gate label and board column.
  - **What may leave this machine:** Jev and hosted agents.
  - **Knowledge base:** the brain folder and shared paths.

  Each row shows its `hq.yml` key and one line on what it does. On/off settings are switches that read On, Off,
  or "Off, not set". Switching an unset setting on and back off writes nothing. Changed rows are marked Unsaved,
  and one save bar for the file stays in view. Workflows follow, to read. There is no server change.
- **Why:** the old Settings was a grid of raw keys with true/false/unset dropdowns that never said what they do,
  with repos kept apart from their checkouts. John picked "Grouped form".
- **Alternatives considered:**
  - The read-then-edit rows of Setup.
  - Keeping the grid and adding help lines.

  John picked the form.
- **Note:** `hosted_agents` is validated but nothing reads it yet, and the page says so.

## 2026-12-04 — `hq web` factory Queue is the board read right to left, one action per row
- **By:** John, in a design session on `hq web`
- **What:** a factory's Queue groups the ranked feed by board column. The order is the board read right to left, as
  `hq feed` ranks it, so what needs a person comes first: the gate column, Review, In Progress, Ready, Next, and
  Backlog when it is on. John chose this over the board's own left-to-right order. Each group has a count and a line on what it means.
  - **Each row** shows the issue's hq web session and its checkout's run, with a conductor stop cut to its
    headline.
  - **The row's one action follows its state:**
    - Answer or Open session for a live session.
    - Decide on GitHub for the gate.
    - Review for Review.
    - Start run for Ready and In Progress with no open run.
    - Spec in session for Next and Backlog.
  - **The More menu** holds the rest. It offers Start run only where the board says the issue is ready or being
    built, and never on the gate or a live run.
  - **The field** to start any issue stays in the toolbar.
  - **No server change.** The old shared item table is gone.
- **Why:** the old Queue was a flat table with the same four buttons on every row, including Start run on items
  that wait on a person. It ignored runs started in hq web and was cut off on a phone. John picked "Grouped by
  column".
- **Alternatives considered:**
  - A Kanban board, which repeats GitHub's own board.
  - A split view like the Inbox, which needs issue bodies from the server.

  John picked grouped.
- **See:** `DESIGN.md`'s `hq web` section, which still says "Spec in chat", waits for John's yes.

## 2026-12-04 — `hq web` factory Setup reads as the pipeline; each row opens to edit in place
- **By:** John, in a design session on `hq web`
- **What:** a factory's Setup is one page with no tabs:
  - **Lanes:** each lane's steps, joined by arrows.
  - **Seats:** each step's seat as one line, with its fallbacks below it.
  - **Per-repo seats and Rules:** the vendor rule, and the tools and secret names.
  - **Roles and Harnesses:** shown for reference.

  Edit opens a row in place with the existing dropdowns. A changed row is marked Unsaved. Each file (`hq.yml`
  lanes, `roster.yml` seats) has one save bar, which stays at the bottom while that section has changes. After a
  pull request opens, the form shows the file as it is again. A factory whose seats are not in a `roster.yml`
  shows the same rows, read-only. An unset `different_vendors` reads "Required (jflow's default)", because jflow
  defaults it to true. There is no server change.
- **Why:** the old Agents and Lanes tabs were walls of open dropdowns and cut-off tables, so the seat chain could
  not be read at a glance. John picked "Read first, expand to edit".
- **Alternatives considered:**
  - Polishing the two tabs.
  - A diagram of the pipeline.

  John picked read first.
- **See:** `DESIGN.md`'s `hq web` section waits for John's yes.

## 2026-12-04 — `hq web` factory Overview is the factory's front page
- **By:** John, in a design session on `hq web`
- **What:** a factory's Overview shows the factory's name and `PRODUCT.md` purpose, then:
  - **Needs you:** the Inbox's own rule, limited to this factory.
  - **Sessions:** its open sessions, counted as the sidebar counts them.
  - **One row each for Queue, Health and Setup:**
    - Queue shows how many items sit in each column.
    - Health shows all-time corrections per change and median sessions per run, plus the check-seat gate.
    - Setup shows who sits in each seat and which repos the factory connects.
  - Each row links into its view. It reuses the overview, queue, setup and inbox endpoints, with no server change.
- **Why:** the old Overview was a grid of number cards that repeated Quality and could not say what the factory needed from its owner. John picked "Factory brief".
- **Alternatives considered:**
  - Polishing the number cards.
  - A timeline of the factory's own sessions.
  
  John picked the brief.
- **See:** shares its rows with Home ([2026-12-03 — `hq web` calls every conversation with a conductor a session](#2026-12-03--hq-web-calls-every-conversation-with-a-conductor-a-session-it-opens-on-home-and-inbox-is-a-triage-split-view)). `DESIGN.md`'s `hq web` section waits for John's yes.

## 2026-12-03 — `hq web` Quality opens on PRODUCT.md's measures and which way they move; one page, no tabs
- **By:** John, in a design session on `hq web`
- **What:** a factory's Quality view is one page. It opens on "How we know it works": corrections per change, median sessions, fix rounds and hours from spec to done, and escaped defects, each for the last 30 days, the 30 days before and all time. Then come the check-seat gate and its replays, Seats split into builder and checker, Repos (a repo opens its runs), and a searchable, filterable Runs table. The server adds `health` and `runs` to the Quality API. The windows end on the index's date and count runs by the UTC date they started. A trend arrow shows only when both windows hold at least 5 runs, and escaped defects get no arrow while recent runs are not yet swept.
- **Why:** the old Scorecard and Benchmarks tabs dumped the CLI's tables and could not say whether the factory was getting better. John picked "Health first" and asked for trends.
- **Alternatives considered:** keeping the tabs and polishing the tables; a seat leaderboard. John picked health first.
- **See:** reads the measures of `PRODUCT.md` "How we know it works"; `DESIGN.md`'s `hq web` section waits for John's yes.

## 2026-12-03 — `hq web` Activity is a timeline of every session; the server records when each session started and last moved
- **By:** John, in a design session on `hq web`
- **What:** Activity lists every session in every factory, issue sessions and live sessions alike, newest movement first and grouped by day (Today, Yesterday, then the date), with a search, factory and status filters and a count. Each row shows the session's state in one line (its question when it waits on you) and the time it last moved. `/api/state` gives each session `started_at` and `updated_at` (UTC ISO 8601): a live session stamps them in memory, an issue session reads them from its log's `at` times, so they survive a restart. Home's Recent sessions sorts by the same time, and both pages use one set of status words (`STATUS_WORD`).
- **Why:** the old Activity table had no times, so it could not say what moved last; John picked the timeline and asked for the server to add the times.
- **Alternatives considered:** a grouped-by-status board or a dense table with columns; John picked the timeline feed.
- **See:** builds on [2026-12-03 — `hq web` calls every conversation with a conductor a session](#2026-12-03--hq-web-calls-every-conversation-with-a-conductor-a-session-it-opens-on-home-and-inbox-is-a-triage-split-view); `DESIGN.md`'s `hq web` section waits for John's yes.

## 2026-12-03 — `hq web` calls every conversation with a conductor a session; it opens on Home, and Inbox is a triage split view
- **By:** John, in a design session on `hq web`
- **What:** the page says "session" wherever it said "chat"; a conductor run on an issue and a live chat are both sessions to the person, so the sidebar's Active sessions lists both without telling them apart. Only the copy changed: routes (`#chat/<id>`), the `/api/chats` endpoints, `chat_permissions` and code names stay. `hq web` opens on Home: a session composer (factory, permissions and seat in its bar), then what needs you and recent sessions. The sidebar drops its `repo#N` run field, since the Queue starts runs, and moves Settings to its foot; Inbox shows a count of sessions waiting for an answer. Inbox becomes a triage split view: Answer (waiting sessions), Decide (escalated issues) and Review on the left, the picked item worked on in a pane on the right, with Spec in session and Start run on an escalated issue. In an issue's session, conductor's raw stop text is hidden when the stop card drawn from it follows, since the card carries the question and the way to answer.
- **Why:** John asked for one word for what the person does with a conductor: "For the user it's just sessions." Home already showed a short "Needs you" list, so Inbox needed a different job: working through the queue without leaving the page.
- **Alternatives considered:** splitting the sidebar into Sessions and Runs; rejected by John for the reason above. Renaming routes, the API and the server too; rejected as a larger change with no gain to the person. For Inbox, a grouped full-width list or a filtered table; John picked the split view.
- **See:** renames the page copy of [2026-12-01 — `hq web` chats live with each local factory's conductor](#2026-12-01--hq-web-chats-live-with-each-local-factorys-conductor) and [2026-12-03 — Live chats auto-allow tools by default](#2026-12-03--live-chats-auto-allow-tools-by-default-settings-changes-the-default-t3-approval-pauses-wait-in-the-turn); `DESIGN.md`'s `hq web` section still describes the old page and waits for John's yes.

## 2026-12-03 — Live chats auto-allow tools by default; Settings changes the default; T3 approval pauses wait in the turn
- **By:** John, in the spec of #191
- **What:** a new live chat in `hq web` starts in `auto`, Auto-allow all, unless `chat_permissions` in `~/.config/hq/factories.yml` or `--chat-permissions` names another mode, on direct ACP and T3 Code alike. Settings has an editable Default chat permissions control that writes `chat_permissions` to `factories.yml` and applies to the next chat with no restart. A T3 Code chat that pauses on an approval or a question shows one Open in T3 Code notice per pause and keeps streaming once the human answers in T3 Code, instead of ending the turn. Issue-run threads opened in T3 Code stay `approval-required`.
- **Why:** T3 Code fixes a thread's `runtimeMode` at launch and its MCP API cannot approve tools, so a chat started in `ask` by default needed a manual approval in T3 Code for every tool call. Dogfooding #181 on 2026-12-02 hit this at once, and showed live T3 Code reports a pause as status `running` with `pendingRequestCount`, which the old check for status `waiting` missed.
- **Alternatives considered:** approving T3 tools over MCP; not possible, T3 Code's MCP API has no such tool. Keeping `ask` and only fixing the pause detection; rejected, because every chat would still stop on its first tool call.
- **See:** sets the default permissions for the chats of [2026-12-01 — `hq web` chats live with each local factory's conductor](#2026-12-01--hq-web-chats-live-with-each-local-factorys-conductor).

## 2026-12-03 — One host first; `hq web` later switches between hosts, so work for one host must not block several
- **By:** John
- **What:** the north star is a person switching between hq hosts in `hq web` as easily as between factories. The near-term goal is one host working well, and nothing built for it may need a rebuild when hosts multiply. DESIGN.md's "Built for one host, ready for several" names the rules: everything a factory owns is named by its id, with a host id to sit beside it later; the page talks only to its server's API through relative paths and keeps nothing in the browser; each host keeps its own settings, sign-ins and live state, with no shared database; and who acts is a GitHub login or a T3 Code sign-in, never a user store of hq's own.
- **Why:** John wants one host solid before building for many, without painting the design into a corner that forces a re-architecture later.
- **See:** narrows the open question about a page across hosts in [2026-12-03 — Three ways in](#2026-12-03--three-ways-in-a-personal-ai-assistant-t3-code-or-each-hosts-hq-web).

## 2026-12-03 — Three ways in: a personal AI assistant, T3 Code, or each host's `hq web`
- **By:** John
- **What:** a person reaches the hosts and factories in three ways, all on the same git and GitHub record: a personal AI assistant acting as the operator (Grok Bot first, or any assistant that can call an MCP endpoint), T3 Code directly in the host's threads, or `hq web`, now described as the human console of an hq host for that host's factories. `hq web` still binds only to `127.0.0.1`; a remote host's page is reached through a tunnel, and serving it more widely, or one page across hosts, waits for the host access-control decision in `PRODUCT.md`. hq is built toward this; it does not work end to end yet.
- **Why:** the operator entry below covered only the assistant. The console and T3 Code are the other two doors, and the docs still called `hq web` a page for local factories only.
- **See:** extends [2026-12-03 — An operator agent manages every host's factories](#2026-12-03--an-operator-agent-manages-every-hosts-factories-through-t3-code-mcp-and-github-grok-bot-fills-it-first) and the `hq web` scope of [2026-12-01 — `hq web` chats live with each local factory's conductor](#2026-12-01--hq-web-chats-live-with-each-local-factorys-conductor).

## 2026-12-03 — An operator agent manages every host's factories through T3 Code MCP and GitHub; Grok Bot fills it first
- **By:** John, after Grok Bot's review of the README board setup
- **What:** an **hq host** is a deployment: a T3 Code server with the hq engine and its factories' repos cloned onto it. It runs one or more factories; "instance" keeps meaning one factory, and no CLI command is renamed. One **operator** agent sits above the conductors of every host. It runs in the cloud and never runs commands: it reaches each host only through T3 Code's MCP endpoint (clone and register repos, start, message, wait for and read threads, read pull requests and CI) and the work through GitHub. It starts each factory's conductor in a T3 Code thread with `hq conduct <repo>#<N>` and follows it; the agents in those threads run the hq CLI and jflow on the host, so the CLI and README stay their interface. The operator never approves: merges beyond an instance's zero-human merges, answers to conductor stops and `needs-human` gates, and anything public or paid stay with a human. Grok Bot fills the operator seat first. Later there can be several hosts, each with one or more factories, under one operator; how access is controlled across hosts is an open decision in `PRODUCT.md`.
- **Why:** John will run several factories and wants one agent to manage them instead of talking to each conductor in turn. Grok Bot runs on xAI's servers, where a CLI is out of reach, and T3 Code's MCP endpoint already gives a remote agent threads, projects and pull request tools.
- **Alternatives considered:** the operator replacing each factory's conductor; rejected, because the conductor's ranking, lanes and wait points work today in any harness, and the operator would have to redo them per factory. Renaming "instance" to mean the host; rejected, because "instance" is the factory in every doc and in `hq instance`.
- **See:** widens Grok Bot's role in [2026-10-14 — Grok Bot](#2026-10-14--grok-bot-chat-interface-signals-and-copy-gate-and-upkeep-move-into-code) and keeps its rule that a relay never approves. Answers the open question in `PRODUCT.md` about a conductor above the factories' conductors.

## 2026-12-02 — Start run on a live chat's card continues conductor in that chat
- **By:** John, in the spec of #189
- **What:** the Start run button on a live chat's A2UI card no longer starts a separate conductor run through `POST /api/threads`. It calls `POST /api/chats/<id>/start`, which settles the card on the server and sends `conductor https://github.com/<owner>/<repo>/issues/<N>` as the chat's next turn, on the chat's own ACP session or T3 Code thread. A settled card has no button and refuses a repeat with 409; a click while the chat answers gets 409 and leaves the card waiting. Queue and sidebar Start run still start their own run thread.
- **Why:** with T3 Code, the spec stayed in the chat's T3 thread while conductor ran in an `hq web` run thread that T3 Code never showed, so the work split in two right after the spec.
- **See:** #189, which changes the Start run action of [2026-12-01 — `hq web` chats live with each local factory's conductor](#2026-12-01--hq-web-chats-live-with-each-local-factorys-conductor).

## 2026-12-02 — hq signs in to T3 Code with MCP OAuth, and stores the tokens outside git
- **By:** John, in the spec of #181
- **What:** `hq t3 login`, `hq t3 logout` and Sign in and Sign out under `hq web` Settings run the MCP OAuth 2.1 flow against T3 Code's `/mcp` endpoint: discovery, dynamic client registration, and an authorization code grant with PKCE S256, `state`, `resource` and `iss` checks. Tokens live in `$XDG_CONFIG_HOME/hq/t3-auth.json`, mode `0600`, keyed by `/mcp` URL, and refresh once on expiry or a 401. `hq web` now starts without a token. `$HQ_T3_TOKEN`, or the variable `t3.token_env` names, still overrides the stored sign-in, and inline tokens still stop the server. A T3 turn whose run does not start within 30 seconds ends with an error. This changes the token rule of [2026-12-02 — `hq web` can run live chats as T3 Code threads, and opens runs in T3 Code](#2026-12-02--hq-web-can-run-live-chats-as-t3-code-threads-and-opens-runs-in-t3-code), which read the token only from the environment.
- **Why:** local T3 Code refuses a `t3 auth session issue` token on `/mcp` with `invalid_mcp_credential`: it takes only OAuth MCP credentials. A turn that never started left the chat running until someone cancelled it.
- **See:** #181, #176.

## 2026-12-02 — `hq web` can run live chats as T3 Code threads, and opens runs in T3 Code
- **By:** John, in the spec of #176
- **What:** `hq web` gets an optional T3 Code bridge over T3 Code's HTTP MCP endpoint, through a small standard-library MCP client. Set by `--t3-url`, `$HQ_T3_URL` or the `t3:` block of `~/.config/hq/factories.yml`, it runs each new live chat as a T3 Code thread, so the chat in `hq web` and the thread in T3 Code are one session. An **Open in T3 Code** action on each chat and each `jflow/<N>` issue run opens the matching thread, launched on the run's worktree when needed. The token comes only from `$HQ_T3_TOKEN`, or the variable `t3.token_env` names; an inline token stops the server. Direct ACP stays the zero-config default, and thread mappings stay in memory.
- **Why:** inspecting diffs, files and a terminal, or steering the agent, meant opening T3 Code by hand and rebuilding a matching thread. MCP is T3 Code's documented automation surface, so hq needs neither the `t3` CLI nor its internal WebSocket.
- **See:** #176, which builds on [2026-12-01 — `hq web` chats live with each local factory's conductor](#2026-12-01--hq-web-chats-live-with-each-local-factorys-conductor).

## 2026-12-01 — `hq web` chats live with each local factory's conductor
- **By:** John, in the spec of #165
- **What:** `hq web` serves every local factory: its `--root`, the folders in `~/.config/hq/factories.yml` and each `--factory`. New chat runs a factory's `spec` seat over ACP straight from the server, in the factory's root, and streams each turn as AG-UI events. Permission requests, the Start run action and Spec in chat on the No spec yet card are A2UI Basic Catalog cards. Chats stay in server memory, with no database and no transcript files; git and GitHub stay the record. Conductor gets no chat mode, and the roster gets no conductor seat.
- **Why:** writing a spec or triaging new work still meant leaving the page for a terminal, and someone with several factories had to run one console per factory. The spec seat already does this work in a terminal session.
- **See:** #165, which builds on [2026-12-01 — `hq web` is a localhost console for conductor runs](#2026-12-01--hq-web-is-a-localhost-console-for-conductor-runs); per-factory views follow in #166.

## 2026-12-01 — `hq web` is a localhost console for conductor runs
- **By:** John, in the spec of #159
- **What:** the rule that hq builds no custom web UI is lifted for one page. `hq web` serves a React page on `127.0.0.1` where the human starts, watches, cancels and answers conductor runs across the connected repos. It streams conductor's `--events json` output as AG-UI events over SSE, logs every answer to `scores/decisions.jsonl`, and rebuilds past runs from `conductor.jsonl`. Its source is in `web/` and its built files ship in the wheel under `cli/hq_web/dist/`. It binds no other address, keeps no database, and has no logins.
- **Why:** with live conductor steps (`conductor#18`), the cross-repo feed (#78) and the decision log (#86) in place, the human still watched log files and reran `hq conduct --answer` by hand. A page on the human's own machine removes that work, and git, `conductor.jsonl`, `scores/decisions.jsonl` and GitHub stay the record.
- **See:** #159, #160 for the wait-point cards that build on it.

## 2026-11-30 — The venture pipeline moves to its own instance, `private/venture-workspace`
- **By:** John, in the spec of #135
- **What:** the open `stage:idea` issues and the files that serve only them leave hq for the private instance `private/venture-workspace`: `WORKFLOW.md`, `TEAM.md`, `routing.yml`, `labels.yml`, `rubrics/`, `skills/`, `overlays/`, `templates/business-repo/`, `evals/`, `.github/ISSUE_TEMPLATE/`, `.github/pull_request_template.md` and `.github/workflows/evidence.yml`. hq drops the `HQ_SKIP_LABELS` variable and the venture-only labels. `routing.yml` becomes optional: `hq check all` and `hq route --suggest` work without it and still check `.jflow/config.json`, while `hq check routing`, `hq route <type>` and `hq docs` keep working where an instance has one. Links in older entries to the moved files are now plain code spans.
- **Why:** the ideas serve a different purpose than building hq, forced the board to skip their labels, and kept personal venture files in hq ahead of its public release. One instance is one factory with one purpose.
- **See:** #135 and [2026-11-27 — One instance is one factory with one purpose; no instance kinds](#2026-11-27--one-instance-is-one-factory-with-one-purpose-no-instance-kinds).

## 2026-11-30 — The roadmap page is renamed the overview page
- **By:** John
- **What:** `docs/roadmap.html` becomes `docs/overview.html`, built by `cli/overview_page.py` from the template `cli/overview_page.html`. The daily check keeps it current.
- **Why:** with the issues gone the page holds no roadmap; it is the file to send when sharing hq, and the name should say so.
- **See:** Updates [2026-11-30 — The roadmap page shows the steering docs only](#2026-11-30--the-roadmap-page-shows-the-steering-docs-only).

## 2026-11-30 — The roadmap page shows the steering docs only
- **By:** John
- **What:** `docs/roadmap.html` shows `PRODUCT.md` and `DESIGN.md` and no longer lists hq's open issues, the Next up card, the filters or the copy buttons. Links between the two docs stay on the page. `cli/roadmap_page.py` no longer calls `gh`, and `status` compares only the docs commit. The roadmap itself stays in hq's open issues and the board.
- **Why:** the page is shared with colleagues, and the issue list was internal queue detail that changed daily. The docs alone explain the factory.
- **See:** Updates [2026-11-27 — The roadmap page is a file in the repo, not a hosted artifact](#2026-11-27--the-roadmap-page-is-a-file-in-the-repo-not-a-hosted-artifact).

## 2026-11-28 — One roster sets every connected repo's jflow seats
- **By:** John, in the spec of #85
- **What:** roles live in `agents/<role>.yml` and harnesses in `harnesses/<name>.yml`. `roster.yml` holds the instance's default jflow seats, its tools, its secret names and per-repo seat overrides, each with a `reason`. Every seat names a role and a harness, and the harness must offer the seat's vendor and model. `hq seats sync` writes each connected repo's `.jflow/config.json` from the roster without `harness`, `role` or `reason`; `--check` reports drift and writes nothing. `hq check seats` and `hq check all` validate the roster, reject secret values in these files and fail when the instance's own `.jflow/config.json` drifts from it. `hq check benchmarks` gates the roster's check seats, so a seat is gated before any repo gets it. `routing.yml` and `TEAM.md` stay until #135.
- **Why:** seats sat in hq's hand-kept `.jflow/config.json`, `routing.yml` and `TEAM.md`, and four of five connected repos had no jflow config. One generated file per repo cannot drift from the roster unnoticed.
- **See:** [2026-11-28 — jflow seats: Gemini specs, Opus builds, Sol checks, in every repo](#2026-11-28--jflow-seats-gemini-specs-opus-builds-sol-checks-in-every-repo).

## 2026-11-28 — `hq.yml` names each setting instead of an instance kind
- **By:** John
- **What:** `hq.yml` drops `kind: work|personal` and replaces it with four explicit settings: `jev`, `hosted_agents`, `env_paths` (all booleans, defaulting to `false`) and an optional `brain` path relative to the instance root. `hq init <dir>` copies one template, rejects `--kind` and writes all three switches as `false`. `hq check all` rejects an `hq.yml` that still contains `kind` with a message naming the replacement settings.
- **Why:** `kind` hid three behaviours a reader could not see in `hq.yml`: defaults for `jev` and `hosted_agents`, which init template ran, and whether `hq brain` read `$HQ_BRAIN`, `../hq-brain` and `$HQ_CODE_DIRS`. Any instance that did not fit `work` or `personal` had to pick one label and take its side effects.
- **See:** #118 and [2026-11-27 — One instance is one factory with one purpose; no instance kinds](#2026-11-27--one-instance-is-one-factory-with-one-purpose-no-instance-kinds).

## 2026-11-28 — jflow seats: Gemini specs, Opus builds, Sol checks, in every repo
- **By:** John
- **What:** hq's `.jflow/config.json` and both `projects/*/project.yml` set the same seats: spec `gemini-4-neon` high; build `claude-opus-5-5` medium with fallback `gemini-4-neon` medium; check `gpt-6.1-sol` high with fallback `gpt-6-astra` high. `oma-space-launch` adds `gemini-4-neon` to its models. The check seat is meant to be `gpt-6.2-sol` but stays on 6.1-sol, because 6.2-sol high's replay (`benchmarks/results/2026-11-27-gpt-6.2-sol-high`) found 21 of 36 defects with 12 clean-run false alarms, and the gate needs 0. project.yml seats hold no vendor or fallback, and hq does not yet apply them to a repo's own config.
- **Why:** one seat table across the instance; build and check stay on different vendors, so jflow never swaps check to `other_vendor`.
- **See:** [2026-11-27 — A check seat changes only after a replay benchmark passes](#2026-11-27--a-check-seat-changes-only-after-a-replay-benchmark-passes).

## 2026-11-27 — Low-risk reversible changes may merge without a human when five guards hold
- **By:** John
- **What:** An instance may opt in to zero-human merge on low-risk, reversible changes such as docs, copy or additive changes behind a feature flag. Five guards must hold: green automated bug review, security review and CI with no unresolved findings; two classifiers agreeing the diff is low risk and needs no human, with sensitive paths such as auth, billing, CI workflows and release config always requiring a human; a trusted prompting author, with bot approvals never filling human slots; commit-bound approvals that reset on unverified pushes; and fast rollback through a merge queue, feature flags or one-step revert, tracked against revert and incident rates.
- **Why:** Anthropic's Claude Code team more than doubled merged PRs from June to September 2026 while cutting revert share by more than 40 percent using these guards. Keeping human attention for ordinary and high-risk changes lowers review wait time without raising reverts.
- **See:** Updates [2026-11-07 — Plan decision 4](#2026-11-07--plan-decision-4-on-low-risk-changes-the-human-reads-the-spec-and-receipt-not-the-diff) and `hq-brain` `wiki/research/verification-and-review.md`.

## 2026-11-27 — A check seat changes only after a replay benchmark passes
- **By:** John
- **What:** the replay seed and runner move into `benchmarks/`, with the 2026-11-08 `openai:gpt-6.1-sol:high` result (17 of 36 defects, 0 false alarms) as the incumbent. `hq check all` fails when a primary check seat in `.jflow/config.json` or `projects/*/project.yml` has no complete replay result that finds as many defects as the incumbent with 0 clean-run false alarms, or 1 fewer with check minutes or tokens cut by 30 percent. Fallback seats are not gated. hq's check seat goes back to `gpt-6.1-sol:high` until `gpt-6.2-sol:high` has a passing result. `check.md` edits in j-skills follow the same rule by hand. The rule in full is in `benchmarks/README.md`.
- **Why:** `hq scores` compares models across different runs, so it cannot tell a weaker checker from easier work. A replay checks the same commits with known defects, so a seat change that loses defects shows before it ships.
- **See:** #101.

## 2026-11-27 — The roadmap page is a file in the repo, not a hosted artifact
- **By:** John
- **What:** `cli/roadmap_page.py build` writes `docs/roadmap.html`, which is committed. The page is no longer published as a claude.ai artifact, and `status` reads what the committed file was built from.
- **Why:** the artifact's domain is blocked on some networks, and only a Claude session could publish it. A file in the repo opens anywhere the repo is cloned and needs no extra tool.
- **See:** Updates the page part of hq-roadmap-github (#111).

## 2026-11-27 — One instance is one factory with one purpose; no instance kinds
- **By:** John
- **What:** an hq instance is one factory: a group of repos that serve one purpose, which the instance's own `PRODUCT.md` states. There is no project layer between the instance and its repos, and a repo with another purpose belongs to another instance or runs `jflow` standalone. An instance is not "personal" or "work": what makes it its own is configuration (connected repos, harnesses and models, lanes, roles, rubrics, scorers, data rules), and access to the repos decides who can see and do the work. Each instance has one knowledge base (`hq-brain`). One conductor per instance works across every connected repo and is the one agent the human talks to, through any interface. What a factory makes is configuration too: software, knowledge articles or reports, on the same loop of spec, make, independent check and done. `PRODUCT.md` is the desired state as understood today and changes on evidence. The steering docs name no person, employer, machine or private repo.
- **Why:** running `jflow spec` and `conductor` inside each repo means changing repo for every spec and run, and the board holds work in six repos. Two fixed kinds and a project layer were two ways to keep work apart; deploying another instance does that with one rule. Docs without personal detail can be shared with colleagues and later published.
- **See:** Updates [2026-11-23 — Deterministic code-defined factory](#2026-11-23--deterministic-code-defined-factory-for-solo-and-multiplayer-work-dual-mode-jflow-github-issuesprskanban-copilot-cli-and-engineinstance-split). The code follows in conductor-from-instance (#117), instance-settings (#118) and instance-repos (#119).

## 2026-11-26 — Public-repo jflow writes are opt-in via config, not gated by default
- **By:** John
- **What:** `jflow`'s GitHub issue/PR mode no longer blocks branch pushes, draft PRs, or `jflow` comments on public repositories by default. Instances or repos that want per-write confirmation on public repos opt in via `confirm_public_writes: true` in config or `git config jflow.confirmPublicWrites true` (which restores the `--confirmed` requirement). The safety rule in `PRODUCT.md` applies to public user-facing deployments/communications and paid actions, not normal PR workflow on owned repos.
- **Why:** The public-write gate originated in the business-idea factory (deploying public websites, emailing customers, spending money). Blocking every draft PR and comment on owned public software repos (like `j-skills`) breaks unattended `conductor` runs, while PR merge already serves as the human review gate. Making it configurable lets each `hq` instance choose its own policy.
- **See:** Updates [2026-11-23 — Deterministic code-defined factory](#2026-11-23--deterministic-code-defined-factory-for-solo-and-multiplayer-work-dual-mode-jflow-github-issuesprskanban-copilot-cli-and-engineinstance-split).

## 2026-11-23 — Deterministic code-defined factory for solo and multiplayer work: dual-mode jflow, GitHub Issues/PRs/Kanban, Copilot CLI and Engine/Instance split
- **By:** John
- **What:** `hq` serves two real environments on one deterministic, code-defined engine: solo personal projects (including the private venture pipeline as one instance use case) and multiplayer work teams across multiple repositories. `jflow` operates in two modes: local **file mode** for standalone solo repos, and **GitHub issue and PR mode** for shared repos, where specs publish to GitHub Issues (with `ready-for-agent`), lasting terms and decisions land in durable repo docs (`DECISIONS.md`, `GLOSSARY.md`), runs execute in isolated branches and git worktrees, PRs carry clean code plus proof receipts with `.jflow/` scratch files kept out of teammates' diffs, and a shared GitHub Project Kanban replaces `ROADMAP.md` (`Next up`, sections) as the live queue. Work uses Copilot CLI to route multiple model vendors through one CLI; home uses Claude Code, Codex and Antigravity, with Grok Bot and Hermes Agent plugging in through the same Issue/PR/Kanban contract. Engine/Instance separation, Python 3.9 support, multiplayer queues and work pilot move out of the Phase 5 gate to first-stage work, and a custom `web-ui` is dropped in favor of GitHub Projects and PRs.
- **Why:** Work multiplayer is needed now, not after 10 personal runs. GitHub Issues, PRs and Project Kanban natively support multiple humans across multiple repos without merge conflicts in a roadmap file, and remove the need to build a custom web portal. Keeping `jflow` dual-mode lets small solo repos avoid PR and worktree ceremony while shared repos get clean PRs and parallel worktrees. Separating the versioned engine from instance repos keeps personal venture workflows and work data isolated while running on the same deterministic code.
- **See:** Updates [2026-11-11 — hq is the software factory](#2026-11-11--hq-is-the-software-factory-a-new-business-is-a-product-it-drives), [2026-11-08 — Plan decision 13](#2026-11-08--plan-decision-13-names-conductor-is-the-one-agent-the-human-talks-to-in-whatever-interface-they-use) and [2026-11-07 — Plan decision 12](#2026-11-07--plan-decision-12-the-daily-projects). Inspired by Warp Factories (factory as versioned code) and Matt Pocock's `grill-with-docs` and `to-spec` skills.

## 2026-11-17 — Runs are sandboxed before hq starts them itself, not sooner
- **By:** John
- **What:** conductor steps run in each CLI's own sandbox, confined to the repo, with keys unreadable and only listed hosts reachable, before any item that starts runs with nobody watching. Until then runs stay as they are, except that the Codex seat is fixed now so it can commit and cannot read `~/.ssh` or the `gh` login. hq builds no sandbox of its own.
- **Why:** while the human starts every run, the sandbox costs more than it protects: a probe on 17 Nov showed it works on Claude and Codex but needs six things designed around, most of them in the check step that drives the real app. Once runs start unattended, it bounds the worst case to one repo. Waiting for five real runs first shows what each project's steps need to reach.
- **See:** ROADMAP.md, sandboxed-runs and codex-seat-commits. Prompted by Anthropic's talk "Rethinking Claude Code Best Practices", 12 Nov 2026.

## 2026-11-16 — Trial verdict: jflow stays, workflow is deleted after a migration
- **By:** John
- **What:** jflow is the flow for a change. workflow is deleted once what other skills still need from it has moved: the git hooks with the pre-push secret scan, `SKILL-IMPACT.md`, the `ROUTING.md` readers, the reviewer exam, `workflow todo` and understand's run reader. Its multi-ticket plans, mutation testing, worktrees, unattended mode and brainstorm, improve, park and realign commands are not carried over.
- **Why:** the three trial runs took 3, 3 and 5 sessions, and no bug was reported in their seven-day windows. The human saw no reason not to switch, on the condition that nothing good is lost; a check on 16 Nov found the hooks would otherwise break every push in vehicle-app and j-skills.
- **See:** [j-skills' ROADMAP.md](https://github.com/johnviklund/j-skills/blob/main/ROADMAP.md) delete-workflow, moved there on 2026-11-17.

## 2026-11-11 — Escaped defects are recorded by jflow, in the run's folder
- **By:** John
- **What:** a bug found after `done` is logged by a jflow command into the folder of the run that shipped it. hq reads it from there, as it reads `run.jsonl`.
- **Why:** jflow also runs in repos hq never sees; a log kept in hq would miss those runs.

## 2026-11-11 — Use before building: hq's Phase 2 waits for the first hq run
- **By:** John
- **What:** hq's Phase 2 items wait until first-hq-run is done. jflow items never wait for hq, because jflow also runs on its own without hq or the conductor.
- **Why:** building the factory cost 5 to 8 sessions per item, against a trial bar of 4, and the plan names machinery creep as its main risk. A real run shows which machinery is needed.

## 2026-11-11 — hq is the software factory; a new business is a product it drives
- **By:** John
- **What:** hq's north star is the software factory in [PRODUCT.md](PRODUCT.md). A new business enters it as a product, through the venture process in WORKFLOW.md.
- **Why:** every decision since 7 Nov builds the factory, while README.md still described a venture HQ. One north star keeps work from drifting.

## 2026-11-11 — The conductor works as a project's foreman first; it ranks across projects once several run
- **By:** John
- **What:** "foreman" is the title the `conductor` skill takes for one project, not a separate skill. With one project, the human talks to the conductor as that project's foreman. Once two or more projects run on their own, the same skill also ranks one queue across them and writes a daily brief.
- **Why:** with one project there is no work across projects to do, so that part waits until it is needed.
- **See:** changes [Plan decision 13](#2026-11-08--plan-decision-13-names-conductor-is-the-one-agent-the-human-talks-to-in-whatever-interface-they-use).

## 2026-11-11 — Steering docs: PRODUCT.md, DESIGN.md, ROADMAP.md, with decisions here
- **By:** John
- **What:** the jflow and hq plan is split into PRODUCT.md (the north star), DESIGN.md (how it is built), ROADMAP.md (the order of work) and this log. Its history moves to docs/archive/.
- **Why:** an 830-line plan mixed vision, design, decisions and status, so neither people nor agents could see the goal.

## 2026-11-08 — Plan decision 15: A person's preferences are visible to the whole instance
- **By:** John, in the jflow and hq plan
- **What:** A person's preferences file is visible to the whole instance and changes by PR, so people learn from each other. Settled 8 Nov.

## 2026-11-08 — Plan decision 14: A project is a list of repos that ship together
- **By:** John, in the jflow and hq plan
- **What:** A project is a list of repos that ship together. Most lists hold one repo. Settled 8 Nov.

## 2026-11-08 — Plan decision 13: Names: conductor is the one agent the human talks to, in whatever interface they use
- **By:** John, in the jflow and hq plan
- **What:** Names: **conductor** is the one agent the human talks to, in whatever interface they use. A **foreman** runs each project, as Warp has one foreman per factory. Both ship from the conductor repo. Settled 8 Nov.

## 2026-11-07 — Plan decision 12: The daily projects
- **By:** John, in the jflow and hq plan
- **What:** The daily projects are vehicle-app and a private work repo. vehicle-app is hq's first project. The work project's settings live only on the work machine, and hq never sees its data.

## 2026-11-07 — Plan decision 11: conductor stays in its own repo and runs jflow without hq, for example on the work laptop
- **By:** John, in the jflow and hq plan
- **What:** conductor stays in its own repo and runs jflow without hq, for example on the work laptop. When hq is present, conductor uses hq's project config. conductor has its own small Jev client, used only when a key is set and switched off by config at work. This reverses an earlier choice to merge conductor into hq, which would have made the work laptop depend on the private hq repo and on Python 3.10.

## 2026-11-07 — Plan decision 10: The flow file and default seats ship with jflow in j-skills
- **By:** John, in the jflow and hq plan
- **What:** The flow file and default seats ship with jflow in j-skills. hq and conductor supply their own seats.

## 2026-11-07 — Plan decision 9: Jev is called only from conductor and hq, never from inside jflow
- **By:** John, in the jflow and hq plan
- **What:** Jev is called only from conductor and hq, never from inside jflow. Without an API key, the caller skips Jev and uses its default.

## 2026-11-07 — Plan decision 8: jflow files and all machine output are JSON
- **By:** John, in the jflow and hq plan
- **What:** jflow files and all machine output are JSON. hq keeps YAML for files people edit and writes jflow's JSON from them. TOML needs Python 3.11, and the work laptop runs 3.9.6. `jflow.py` passes its tests on 3.9.

## 2026-11-07 — Plan decision 7: One fixed flow, defined in a small data file and run by one script
- **By:** John, in the jflow and hq plan
- **What:** One fixed flow, defined in a small data file and run by one script. No general workflow engine.

## 2026-11-07 — Plan decision 6: Triage belongs to hq
- **By:** John, in the jflow and hq plan
- **What:** Triage belongs to hq.

## 2026-11-07 — Plan decision 5: No personal names in commands or labels
- **By:** John, in the jflow and hq plan
- **What:** No personal names in commands or labels. `needs-john` becomes `needs-human`.
- **See:** Changes the `needs-john` label named in [2026-10-14 — Grok Bot](#2026-10-14--grok-bot-chat-interface-signals-and-copy-gate-and-upkeep-move-into-code).

## 2026-11-07 — Plan decision 4: On low-risk changes the human reads the spec and receipt, not the diff
- **By:** John, in the jflow and hq plan
- **What:** On low-risk changes the human reads the spec, the newest receipt and the open items, not the diff. Review this after one week. A run shipped in the last seven days counts as unsettled, because its bug window is still open.

## 2026-11-07 — Plan decision 3: The spec for an hq task is a live session with the human, started from the issue
- **By:** John, in the jflow and hq plan
- **What:** The spec for an hq task is a live session with the human, started from the issue.

## 2026-11-07 — Plan decision 2: Build the run record now
- **By:** John, in the jflow and hq plan
- **What:** Build the run record now. Done: j-skills `7a0d989`.

## 2026-11-07 — Plan decision 1: No fixed model rules
- **By:** John, in the jflow and hq plan
- **What:** No fixed model rules. Three rules stay in code because they are about safety: anything public or paid waits for `needs-human`; the checker never edits product code; secrets never go into config or records. Builder and checker on different vendors becomes a default that has to win on scores. A seat changes only through a scored comparison.
- **See:** Supersedes the model rules in [2026-10-14 — Seats](#2026-10-14--seats-a-build-model-and-a-planreview-model-per-member-subscriptions-only).

## 2026-10-29 — hq uses j-skills as a pinned user, with overlays, and feeds fixes back upstream
- **By:** John
- **What:** hq installs six j-skills skills (verify, design, workflow, plain, retro, understand) at the release pinned in `skills/j-skills.yml`, with `hq skills install`. hq changes how a skill behaves only through overlays in `overlays/j-skills/`, which take effect when their hq PR merges. A fix that would help any j-skills user is also opened as an ordinary PR on j-skills, worded without hq's names; hq never waits for it. Moving the pin is a harness upgrade and goes through evals. New task type `improve` carries these changes.
- **Why:** j-skills is open source and John uses it on other projects, so hq's needs must not change it directly, yet hq's real work is the best source of improvements for it. Pin plus overlays lets hq move at its own pace and keeps j-skills' dependency on hq at zero.
- **Alternatives considered:** a fork of j-skills that hq agents auto-merge into (drifts, and John merges two histories by hand); giving hq agents merge rights on j-skills (its changelog is what outside users trust); tracking j-skills `main` (John's in-progress work would break hq).
- **See:** `skills/README.md`, WORKFLOW.md §11

## 2026-10-14 — Grok Bot: chat interface, signals and copy; gate and upkeep move into code
- **By:** John (from Grok Bot's review of the repo)
- **What:** Grok Bot sends John `needs-john` decision cards in chat, sweeps X and news into hq-brain daily (task type `signal`), may open idea issues (max 3 a week) and now writes marketing copy (Hermes reviews). John decides with `/approve` or `/reject` on GitHub; the `needs-john` workflow (`hq gate`) accepts only the owner and restores the label if anyone else removes it. Monthly gardening and the scorecard run as the `maintenance` workflow, and Hermes acts on its issue.
- **Why:** play to Grok Bot's real-time X and web strength and John's chat habit, without letting a relay agent hold the approval. Hermes builds with Sol, a coding model, so copy fits Grok Bot better.
- **Alternatives considered:** Grok Bot relaying John's chat answers back to GitHub; rejected because a tricked or compromised relay could approve paid or public actions.

## 2026-10-14 — Seats: a build model and a plan/review model per member, subscriptions only
- **By:** John
- **What:** Claude Code builds with Opus 5.5 and plans and reviews with Fable 5.1 (Sonnet and Haiku as helpers), on Claude Max, on local machines. Codex, Hermes and OpenClaw build with Sol (`gpt-6.1-sol`) and plan and review with Astra (`gpt-6-astra`), on ChatGPT Pro; Hermes and OpenClaw run on a local host. Grok Bot picks its own Grok model on xAI's hosted VM.
- **Rules (enforced by `hq check routing`):** OpenAI models are GPT-6.x only; Sol never plans or reviews; maker and reviewer are always different model families.
- **Why:** no API billing (too expensive), so Anthropic models run only inside Claude Code. Sol is a strong, cheap builder but not a planner or reviewer; Fable and Astra are. With three OpenAI members, Claude Code reviews all their code (onboarding, infra, QA, backend, payments), and OpenClaw reviews Claude's UI.
- **See:** TEAM.md "Seats", `routing.yml`

## 2026-10-14 — Jev makes narrow typed decisions inside hq, never work or reviews
- **By:** John
- **Why:** it is cheap, fast and returns calibrated confidence, which fits "code over instructions". Code acts only above a confidence threshold and falls back to an agent or John. It never sees hq-evals-private.

## 2026-10-14 — The hq brain is git plus a local search index, not a server
- **By:** John
- **Why:** Grok Bot runs on an xAI-hosted VM that can't join Tailscale, and a laptop-only brain disappears when the laptop is off. Git is the source of truth everyone can reach; each machine builds its own SQLite index. Sources follow the LLM-wiki pattern: immutable raw text, a curated wiki, an index and a log.
- **Alternatives considered:** brain hosted on a local host behind Tailscale; may return later as an optional semantic-search server.
- **See:** [hq-brain](https://github.com/johnviklund/hq-brain)

## 2026-10-13 — New models and members join only through evals
- **By:** John
- **Why:** models are released every 3–4 weeks, and impressions are unreliable. Every candidate passes the safety and baseline suites and is compared to the incumbent on the same tasks before doing real work.
- **See:** `evals/README.md`

## 2026-10-13 — Team knowledge lives in hq git, not in harness memory
- **By:** John
- **Why:** each harness's memory is private and unreviewed. Learnings, decisions and skills in `hq` are shared, reviewed and versioned.
- **See:** [hq-brain `wiki/lessons/`](https://github.com/johnviklund/hq-brain/tree/main/wiki/lessons), which replaced `learnings/` on 2026-11-26, WORKFLOW.md §11

## 2026-10-13 — Shared baseline skills plus one primary role per agent
- **By:** John
- **Why:** identical generalists collide and blur accountability; model-only differences ignore what skills and tools add. A coordinator routes work by a table that the scorecard updates.
- **Alternatives considered:** all agents identical and self-selecting tasks.

## 2026-10-13 — Nothing is done without evidence verified by a different agent
- **By:** John
- **Why:** reviewers need something to judge. Every Done-when item names its evidence; UI work needs before and after screenshots; the reviewer reproduces at least one item.
