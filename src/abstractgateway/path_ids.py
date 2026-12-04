"""Ids in a route's path: a run id or an artifact id the gateway could never have issued is refused.

AbstractRuntime issues run ids and artifact ids of letters, digits, `_` and `-` (its own rule for an
explicit run id, `[A-Za-z0-9_-]+`, and for an artifact id), and its stores name a file after each id.
An id of another shape, or longer than a file name can hold, can name no run or artifact: it is the
caller's error (400) before any store is read. Without this check a 300-character run id reached
the file store and came back as a 500 whose body carried the store's absolute path ("File name too
long: '/.../run_aaa...json'").

One app-wide dependency (`app.py`) checks every route's `run_id` and `artifact_id` path parameters.
"""

from __future__ import annotations

import re

from fastapi import HTTPException
from starlette.requests import HTTPConnection

# 200 leaves room for the stores' prefixes and suffixes (`run_<id>.json`, sidecars) under the
# 255-byte file-name limit.
PATH_ID_MAX_CHARS = 200
_PATH_ID = re.compile(r"[A-Za-z0-9_-]{1,%d}" % PATH_ID_MAX_CHARS)
_PATH_ID_PARAMS = {"run_id": "a run id", "artifact_id": "an artifact id"}


def path_id_problem(name: str, value: str) -> str:
    """The 400 sentence for a path id of the wrong shape, or "" when it is well formed."""

    if _PATH_ID.fullmatch(value):
        return ""
    return (
        f"`{name}` is not {_PATH_ID_PARAMS.get(name, 'a valid id')}: letters, digits, '_' and '-', "
        f"1 to {PATH_ID_MAX_CHARS} characters."
    )


def path_id_guard(conn: HTTPConnection) -> None:
    """App dependency: 400 for a malformed `run_id` / `artifact_id` path parameter (the id is not echoed)."""

    for name in _PATH_ID_PARAMS:
        value = conn.path_params.get(name)
        if value is None:
            continue
        problem = path_id_problem(name, str(value))
        if problem:
            raise HTTPException(status_code=400, detail=problem)


__all__ = ["PATH_ID_MAX_CHARS", "path_id_guard", "path_id_problem"]
