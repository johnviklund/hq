# Private ledgers and visibility rules

`hq` verifies the visibility and audience of every source repository and destination repository before it logs, stages, or writes ledger data. When a factory connects a restricted repository to a wider destination, `hq` keeps private records out of wider logs, `scores/` files, and reports. Every example on this page is synthetic.

## How private ledgers work

`hq` checks repository visibility and audience through GitHub before `hq decisions sync`, `hq sweep`, `hq scores`, `hq trials`, `hq gate`, `hq conduct`, `hq improve`, and `hq brain dream` emit records.

- **Fail closed on unknown visibility or audience.** When `hq` cannot verify a source or destination repository, it exits with a non-zero status before logging, staging, or writing anything.
- **Store private decisions locally outside git.** Private decisions and private sweep state live under `$XDG_STATE_HOME/hq/ledgers/<factory-key>/` with mode `0700` on directories and `0600` on files. `hq` refuses to read or write a ledger that is a symlink, sits inside git, or has group or world permissions.
- **Authorize local readers.** `hq decisions read --include-private` and `hq web` verify the local GitHub login, instance owners, and repository access before returning private records. An unauthorized read fails closed.
- **Opt in to anonymous counts.** Restricted sources emit zero wider markers and zero counts by default. Pass `--anonymous-counts` to emit numeric totals only after every source and destination passes verification. Unknown visibility or unknown audience emits zero counts even with `--anonymous-counts`.

## Safe pause checklist

Use this checklist when a connected repository changes visibility, changes audience, or raises a privacy concern. Do not delete evidence, rewrite git history, or grant wider workflow permissions.

1. Disable the scheduled ledger workflow in the factory repository, such as `example-org/public-factory/.github/workflows/defect-sweep.yml`, through GitHub Actions or `hq web`.
2. Confirm no active `defect-sweep` workflow run is in progress before changing configuration.
3. Leave existing `scores/` files, git history, and workflow logs intact as evidence for private review.
4. Keep `permissions: contents: write` unchanged in `.github/workflows/defect-sweep.yml` and avoid adding broader token scopes.
5. Verify local cron or timer jobs for `hq sweep`, `hq decisions sync`, and `hq scores scorecard` are paused on your workstation.

## Private review checklist

Run this review locally on an owner machine, never in a public issue or pull request comment. Replace synthetic names such as `example-org/public-factory`, `example-org/private-app`, and `/srv/example-host/private-app` with your own repositories during the private check.

1. Check every entry in `hq.yml` `repos`, `.hq/repos.yml`, and `.hq/scores-repos.txt` to confirm current membership and git remotes.
2. Verify each repository's GitHub visibility and collaborator audience with `gh api repos/example-org/private-app`.
3. Confirm the local private ledger sits outside git with owner-only modes:
   ```sh
   stat -c '%a %U %n' "$HOME/.local/state/hq/ledgers" "$HOME/.local/state/hq/ledgers/"* "$HOME/.local/state/hq/ledgers/"*/*.jsonl
   ```
   Directories must show `700` and files must show `600`.
4. Read merged decisions with an authorized local account and confirm no private entries exist in `scores/decisions.jsonl`:
   ```sh
   hq decisions read --include-private --json
   ```
5. Inspect recent `scores/decisions.jsonl`, `scores/sweeps.jsonl`, `scores/trials.jsonl`, `docs/scorecard.md`, workflow logs, and `GITHUB_STEP_SUMMARY` output for any restricted repository name, path, commit hash, URL, or text.
6. Record any remediation notes in a private repository or private local note, never in a public repository or pull request.

## Safe resumption checklist

Complete every item before re-enabling scheduled ledger writes.

1. Confirm the `private-ledgers` visibility and audience checks are deployed on the factory default branch.
2. Run dry runs locally against the factory repository and confirm zero restricted names, paths, commit hashes, URLs, or text appear in stdout or stderr:
   ```sh
   hq decisions sync --dry-run
   hq sweep --dry-run
   ```
3. If you want numeric totals for verified restricted sources, test `--anonymous-counts` in a dry run and verify the output shows counts only.
4. Rebuild the local scores index and check the generated scorecard without committing restricted entries:
   ```sh
   hq scores index
   hq scores scorecard --check
   ```
5. Run the factory validation suite and confirm every check exits 0:
   ```sh
   hq check all
   hq check web
   ```
6. Re-enable `.github/workflows/defect-sweep.yml`, trigger one `workflow_dispatch` run, and verify the run log, step summary, and commit diff contain zero restricted markers before relying on the daily schedule.
