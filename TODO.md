# To do

- Move this repo's personal files (`projects/`, `routing.yml`, `TEAM.md`, `WORKFLOW.md`, `learnings/`, `rubrics/`, `overlays/`, `cli/roadmap_page.py`) into a separate personal instance repo before open-source publication; left out of engine-split.
- `install` verb: build a wheel from HEAD, install it in a fresh venv and run `hq` there; the driver is `.jflow/engine-split/drive.py` in commit ae0478e (`Proof.__init__`). Add it through `verify.maintain` to the repo's `control` CLI; `hq-py39` drove the same path on Python 3.9 in `.jflow/hq-py39/drive.py`, commit 4f485cb.
