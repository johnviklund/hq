# To do

- Move this repo's personal files (`routing.yml`, `TEAM.md`, `WORKFLOW.md`, `rubrics/`, `overlays/`, `cli/roadmap_page.py`) into a separate personal instance repo before open-source publication; left out of engine-split.
- `hq learn new` tags that start with `-`, such as `--tags=ci,--force`: brain.py's `--tags` list reads them as flags, so `--force` slips through and skips the duplicate check. Reject such tags in hq, or give `brain.py learn new` a repeatable `--tag` (check-2 defect 1 of #134).
- `install` verb: build a wheel from HEAD, install it in a fresh venv and run `hq` there; the driver is `.jflow/engine-split/drive.py` in commit ae0478e (`Proof.__init__`). Add it through `verify.maintain` to the repo's `control` CLI; `hq-py39` drove the same path on Python 3.9 in `.jflow/hq-py39/drive.py`, commit 4f485cb.
- Separate-context research stage before `build`: benchmark on a complex repo (`cx-intelligence`) once `#95` (`replay-command`) tracks tokens and minutes, before adding any new stage to `jflow` (from Ben Holmes's Warp Factories post, 2026-11-24).
- Cheap/open-weight seats for the `direct` lane: test once `#84` (`lanes`) and `#101` (`replay-benchmark`) exist with cost columns (from Ben Holmes's Warp Factories post, 2026-11-24).
- Platform-specific runners in `harnesses/` (e.g., macOS host for native desktop/iOS verification): only add when a project needs one (from Ben Holmes's Warp Factories post, 2026-11-24).
- Roadmap page: list only issues opened by people with write access to hq, since anyone can open an issue on the public repo; `cli/roadmap_page.py` escapes their HTML but still shows them (left open in #111, 2026-11-26).
- `hq scores` labels a file-mode run by its checkout's folder name, so an index built in an `hq conduct` worktree shows hq's runs under `100`, not `hq`; use the origin's short name, as the Repos table already does (left open in #100, 2026-11-28).
