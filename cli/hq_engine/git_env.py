"""The git variables that would point hq at another repo than the one it names (#368). hq.py, brain.py and overview_page.py
each drop them once, before their first git call, thread or child process, so their children start without them too."""
from __future__ import annotations

import os

REPO_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
             "GIT_INDEX_FILE", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_IMPLICIT_WORK_TREE", "GIT_PREFIX",
             "GIT_REPLACE_REF_BASE", "GIT_CONFIG")


def drop_repo_vars() -> None:
    """Leaves GIT_NO_REPLACE_OBJECTS, GIT_CONFIG_COUNT, GIT_CONFIG_PARAMETERS and every other variable as it is."""
    for name in REPO_VARS:
        os.environ.pop(name, None)
