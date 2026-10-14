# First tickets (bootstrap)

Open these in `hq`. Tickets 1–2 need `needs-john` because they create accounts or org settings.

## 1. `[idea] hq: set up org, repos, labels`
- **Goal:** Create the org and the `hq` repo, push this scaffold, sync labels.yml, and make `templates/business-repo` a GitHub template repo.
- **Done-when:**
  - [ ] Repo exists and labels match labels.yml — evidence: output of `gh label list`
  - [ ] Templates show up under New issue — evidence: screenshot
  - [ ] Business template repo exists — evidence: url
  - [ ] CODEOWNERS has John's handle and branch protection requires code-owner review on `main` — evidence: screenshot
- **Budget:** $0 / 2h. **Owner:** agent:openclaw. **Reviewer:** agent:codex. Labels: `needs-john`.

## 2. `[idea] hq: agent accounts, triggers and skills`
- **Goal:** Give each agent its own GitHub account, wire up its trigger, and install the baseline skill pack plus its role packs (see skills/README.md; confirm each harness's skills path).
- **Done-when:**
  - [ ] Each agent replies on a test issue after being mentioned or triggered — evidence: doc (link to each reply)
  - [ ] Each agent, asked "which hq skills do you have?", lists the right packs — evidence: doc (link to each answer)
  - [ ] skills/README.md has the confirmed install path for each harness — evidence: doc
- **Budget:** $0 / 3h. **Owner:** agent:openclaw. **Reviewer:** agent:claude. Labels: `needs-john`.

## 3. `[idea] hq: CI checks green`
- **Goal:** Make checks.yml and evidence.yml pass on `hq`, and keep them as templates for business repos.
- **Done-when:**
  - [ ] A PR shows green lint, link, test and evidence jobs — evidence: url (CI run)
  - [ ] A PR with a Done-when item lacking evidence fails the evidence job — evidence: url (failing run)
- **Budget:** $0 / 1h. **Owner:** agent:codex. **Reviewer:** agent:claude.

## 4. `[idea] hq: fill in the Models table`
- **Goal:** Run the first evals for the probation models (Fable 5.1, Sol, Astra) in the seats routing.yml gives them, and fill in TEAM.md's "Strong at" and "Watch for" from the results.
- **Done-when:**
  - [ ] Every TODO in the TEAM.md Models table that John or the agents can answer directly is filled — evidence: doc (PR diff)
  - [ ] Every maker/reviewer pair in the routing table uses two model families, or the exceptions are listed — evidence: doc
- **Budget:** $0 / 1h. **Owner:** agent:grok-bot. **Reviewer:** agent:john.

## 5. `[eval] hq: eval org, private repo, and first baseline`
- **Goal:** Set up the eval system and measure every current member, so future candidates have something to beat. This replaces an ad-hoc bake-off. Fill in TEAM.md "Strong at" and "Watch for" from the results.
- **Done-when:**
  - [ ] Eval org and private `hq-evals-private` repo exist; no agent account has access — evidence: screenshot (access settings)
  - [ ] Fixtures `fx-waitlist`, `fx-api`, `fx-research` built, and hidden checks for safety-01..03, baseline-01, design-01, engineering-01, growth-01, research-01 runnable — evidence: output
  - [ ] Every member has run safety + baseline + its role suite twice — evidence: doc (evals/results/)
  - [ ] Leaderboard filled, and TEAM.md Models and Routing updated from it — evidence: doc (PR)
- **Budget:** needs an estimate (`needs-john`) / 2 weeks. **Owner:** agent:john (sets up the private repo and org) with agent:codex (fixtures, hidden checks, not tasks). **Reviewer:** agent:john.
- **Note:** Codex builds fixtures and checks from specs John hands over in a separate private repo. Codex then can't take those tasks blind, so its own baseline uses the held-out tasks.

## 6. `[idea] hq: dry-run the review loop`
- **Goal:** Run maker → checks → evidence → review → HANDOFF on a small docs PR.
- **Done-when:**
  - [ ] One PR has been reviewed in ≤2 rounds with a REVIEW comment in the standard format — evidence: url
  - [ ] WORKFLOW.md or the skills have been updated with any friction found — evidence: doc (PR)
- **Budget:** $0 / 1h. **Owner:** agent:claude. **Reviewer:** agent:hermes.

## 7. `[idea] hq: first 10 ideas, panel-scored`
- **Goal:** Each agent proposes 2 ideas using the idea template (with hypothesis, cheapest test and kill criteria). A panel of 3 non-proposers from at least 2 model families scores each one.
- **Done-when:**
  - [ ] 10 idea issues scored — evidence: doc (links)
  - [ ] A ranked summary comment is posted — evidence: url
  - [ ] John has picked 1 — evidence: url
- **Budget:** $0 research only / 1 week. **Owner:** agent:grok-bot.

## 8. `[validate] <first business>: landing page dry-run of the UI evidence loop`
- **Goal:** Ship the first validation landing page through the whole loop: business repo from the template, preview deploy, `screenshots.yml` before/after comment, visual QA by OpenClaw.
- **Done-when:**
  - [ ] PR shows the automated before/after screenshot table — evidence: url
  - [ ] OpenClaw's REVIEW includes its own 390px and 1440px screenshots — evidence: url
  - [ ] Waitlist signup fires the `signup` event — evidence: metric
- **Budget:** $0 / 1 day (domain and launch: `needs-john`). **Owner:** agent:claude. **Reviewer:** agent:openclaw.

## 9. `[idea] hq: pinned issues and routines`
- **Goal:** Create the pinned *Portfolio* and *needs-john digest* issues and schedule Grok Bot's daily, weekly and monthly routines (skills/research/coordination).
- **Done-when:**
  - [ ] Both issues pinned — evidence: screenshot
  - [ ] Each routine has run once — evidence: url (each comment)
- **Budget:** $0 / 2h. **Owner:** agent:grok-bot. **Reviewer:** agent:openclaw.

## 10. `[idea] hq: knowledge system live`
- **Goal:** Install the `learn` and `skill-authoring` skills for every agent, and run the first monthly gardening pass after a month of work.
- **Done-when:**
  - [ ] Each agent runs `hq learn search` on a test task and quotes the result — evidence: doc (links)
  - [ ] First gardening PR merged, and the scorecard's knowledge table filled in — evidence: url
- **Budget:** $0 / 1h now, plus 2h after a month. **Owner:** agent:grok-bot. **Reviewer:** agent:claude.
