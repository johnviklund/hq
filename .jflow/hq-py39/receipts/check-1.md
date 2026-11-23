# check-1 @ 8053d23 · gpt-6.2-sol high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3.14 .jflow/hq-py39/drive.py 1` → Python 3.9.25: install and five CLI commands passed, hq 0.1.0, Needs Human |
| 2 | BROKEN | defect 1 |
| 3 | PROVED | `python3.14 .jflow/hq-py39/drive.py 3` → Python 3.9.25: wheel built, pyproject.toml and METADATA both declare >=3.9 |
| 4 | PROVED | `uv run -q --no-project --with pyyaml --python 3.14 python .jflow/hq-py39/drive.py 4` → Valid YAML: default Python runs pytest, then setup-python 3.9 and pytest |
| 5 | PROVED | `uv run -q --no-project --with pyyaml --python 3.14 python .jflow/hq-py39/drive.py 5` → Python 3.14.8: four CLI commands passed, both projects listed, ui route JSON |

## Defects

- 1. [use] `tests/test_hq.py`, `test_board_columns_follow_labels`: From a checkout with `.[test]` installed on Python 3.9, the suite reports 140 passes. The board test imports `cli/hq.py` from the checkout. The installed package should supply `hq` for the suite's engine tests. Evidence: ran `../venv/bin/python -c 'import sys, pytest; result = pytest.main(["-q", "tests/test_hq.py::test_board_columns_follow_labels"]); print(sys.modules["hq"].__file__); sys.exit(result)'` → `…/source/cli/hq.py`

## Maybes

- none
