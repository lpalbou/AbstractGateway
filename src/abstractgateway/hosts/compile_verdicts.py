"""Compile verdicts kept across restarts (`<gateway data dir>/cache/workflow_compile_verdicts.json`).

The first runtime a gateway process builds compiles every workflow version in the workflow folder
to learn which ones compile (`bundle_host._compiled_here`): a bundle that does not compile is left
out of every listing. Measured on 280 workflow files (626 flows): `compile_visualflow` took 2.4 s of
a 3.8 s runtime build (the imports its first call triggers included), paid after every restart
before the first person's workflows, tools and settings could answer; keeping the verdicts brought
those answers 1.2 to 2 s sooner. The verdict of a file depends on the file and on the compiler, so
it is kept on disk and the next process registers those workflows deferred
(`_DeferredWorkflowSpec`: compiled for real the first time a run or a page needs them), exactly as a
second runtime of the same process does.

A verdict is reused only when ALL of these are unchanged:
- the bundle file: its path and its CONTENT (SHA-256 of the file's bytes, 14 ms for the 280 files /
  4 MB of the measuring machine). A file replaced with other content of the same size and
  modification time (a restore, `cp -p`, `rsync -t`) is compiled again;
- the compiler (`compiler_fingerprint`): the Python version, and the version of every package the
  compile path imports that can change its result (traced by compiling the 83 shipped flows:
  AbstractRuntime, AbstractCore, AbstractAgent, the capability plugins AbstractVoice, AbstractMusic,
  AbstractVision and Abstract3D, pydantic, pydantic-core, RestrictedPython); for a package installed
  from a source checkout (editable: its version does not change when its code does) also the path,
  size and modification time of each of its `.py` files; and the gateway's own
  `hosts/bundle_host.py` (namespacing, the compile step). Any update of these packages, or any edit
  of `bundle_host.py`, compiles everything again once: the first restart after most updates gets
  the smaller gain.
Only compiles that SUCCEEDED are recorded (a failed bundle is compiled, and skipped with its
reason, by every process). A full rebuild (`POST /bundles/reload {"full": true}`) compiles
everything for real and renews the records. An unreadable or foreign file is ignored and
rewritten; temp files a crash left behind are removed. Should a recorded workflow still fail to
compile at first use (something the fingerprint does not cover), that run fails saying so, the
verdict is dropped at once (`forget`), and the next restart compiles the file and leaves it out
with the warning, as before this cache existed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

FORMAT = 2
STORE_NAME = "workflow_compile_verdicts.json"
STALE_TEMP_AGE_S = 600.0  # a temp file older than this is a crashed writer's (a write takes milliseconds)

# The packages the compile path imports that can change whether a flow compiles (module, distribution).
FINGERPRINT_PACKAGES = (
    ("abstractruntime", "AbstractRuntime"),
    ("abstractcore", "abstractcore"),
    ("abstractagent", "abstractagent"),
    ("abstractvoice", "abstractvoice"),
    ("abstractmusic", "abstractmusic"),
    ("abstractvision", "abstractvision"),
    ("abstract3d", "abstract3d"),
    ("pydantic", "pydantic"),
    ("pydantic_core", "pydantic_core"),
    ("RestrictedPython", "RestrictedPython"),
)

_lock = threading.Lock()
_fingerprint: Optional[str] = None
_store_path: Optional[Path] = None  # the file `_entries` was loaded from
_entries: Dict[str, Dict[str, Any]] = {}
_dirty = False


def _key(ckey: tuple) -> Optional[str]:
    bid, bver, sig = ckey
    if not sig:
        return None
    return f"{sig[0]}\x00{bid}\x00{bver}"


def file_digest(path: str) -> Optional[str]:
    """SHA-256 of the file's bytes, or None when it cannot be read."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _package_part(module: str, dist: str) -> str:
    import importlib.metadata as md
    import importlib.util

    try:
        version = md.version(dist)
    except Exception:  # noqa: BLE001 - not installed: that is part of the fingerprint too
        version = "absent"
    try:
        spec = importlib.util.find_spec(module)
    except Exception:  # noqa: BLE001
        spec = None
    origin = Path(spec.origin).resolve() if spec is not None and spec.origin else None
    if origin is None or "site-packages" in origin.parts or "dist-packages" in origin.parts:
        return f"{module}={version}"
    # A source checkout (editable install): its code changes without its version.
    root = origin.parent
    h = hashlib.sha256()
    for p in sorted(root.rglob("*.py")):
        try:
            st = p.stat()
        except OSError:
            continue
        h.update(f"{p.relative_to(root)}:{st.st_size}:{st.st_mtime_ns};".encode())
    return f"{module}={version}@{h.hexdigest()[:16]}"


def compiler_fingerprint() -> str:
    """What a compile verdict depends on besides the bundle file (computed once per process: a few ms
    with installed packages, 50-70 ms with source checkouts on the measuring machine)."""
    global _fingerprint
    if _fingerprint is not None:
        return _fingerprint
    h = hashlib.sha256(f"format={FORMAT};python={sys.implementation.name}-{sys.version}".encode())
    for module, dist in FINGERPRINT_PACKAGES:
        h.update(_package_part(module, dist).encode())
    try:
        h.update((Path(__file__).resolve().parent / "bundle_host.py").read_bytes())
    except OSError:
        h.update(b"?")
    _fingerprint = h.hexdigest()
    return _fingerprint


_store_path_memo: tuple = ("", None)


def store_path() -> Path:
    """`<gateway data dir>/cache/workflow_compile_verdicts.json`. With the data dir in the environment
    (`serve` always exports it), it is resolved once per value (a build looks it up for each of its
    bundle files); without it (the default depends on the working directory), every time."""
    global _store_path_memo
    from ..users import gateway_data_dir_from_env

    env_key = "\x00".join(os.environ.get(k) or "" for k in (
        "ABSTRACTGATEWAY_DATA_DIR", "ABSTRACTFLOW_RUNTIME_DIR", "ABSTRACTFLOW_GATEWAY_DATA_DIR"))
    if not env_key.strip("\x00"):
        return gateway_data_dir_from_env() / "cache" / STORE_NAME
    memo_key, memo_path = _store_path_memo
    if memo_path is not None and memo_key == env_key:
        return memo_path
    path = gateway_data_dir_from_env() / "cache" / STORE_NAME
    _store_path_memo = (env_key, path)
    return path


def _remove_stale_temps(path: Path) -> None:
    """Temp files of a writer that crashed between its write and its replace."""
    now = time.time()
    try:
        for tmp in path.parent.glob(f".{path.name}.*.tmp"):
            try:
                if now - tmp.stat().st_mtime > STALE_TEMP_AGE_S:
                    tmp.unlink()
            except OSError:
                continue
    except OSError:
        pass


def _load_unlocked(path: Path) -> None:
    """Read the store at `path` into `_entries` (once per path)."""
    global _store_path, _entries, _dirty
    if _store_path == path:
        return
    _store_path, _entries, _dirty = path, {}, False
    _remove_stale_temps(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except Exception as e:  # noqa: BLE001 - a cache: an unreadable file is rewritten at the next flush
        logger.warning("workflow compile verdicts at %s ignored (%s)", path, e)
        return
    if not isinstance(raw, dict) or raw.get("format") != FORMAT or raw.get("fingerprint") != compiler_fingerprint():
        return  # another compiler (an update): everything is compiled again and recorded anew
    entries = raw.get("entries")
    if isinstance(entries, dict):
        _entries = {str(k): v for k, v in entries.items() if isinstance(v, dict)}


def lookup(ckey: tuple) -> Optional[Dict[str, tuple]]:
    """{flow id: (workflow id, entry node)} recorded by an earlier process for this exact file (same path,
    same bytes) under this compiler, or None."""
    key = _key(ckey)
    if key is None:
        return None
    path = str(ckey[2][0])
    try:
        with _lock:
            _load_unlocked(store_path())
            hit = _entries.get(key)
    except Exception:  # noqa: BLE001 - a cache miss, never a build failure
        return None
    if not isinstance(hit, dict) or hit.get("path") != path or not hit.get("sha256"):
        return None
    if file_digest(path) != hit.get("sha256"):
        return None  # other bytes at this path: compiled again
    flows = hit.get("flows")
    if not isinstance(flows, dict) or not flows:
        return None
    out: Dict[str, tuple] = {}
    for fid, row in flows.items():
        if not (isinstance(row, list) and len(row) == 2 and all(isinstance(x, str) for x in row)):
            return None
        out[str(fid)] = (row[0], row[1])
    return out


def record(ckey: tuple, flows: Dict[str, tuple]) -> None:
    """A successful compile of this file (written at the next `flush`)."""
    global _dirty
    key = _key(ckey)
    if key is None:
        return
    path = str(ckey[2][0])
    digest = file_digest(path)
    if digest is None:
        return
    try:
        with _lock:
            _load_unlocked(store_path())
            _entries[key] = {"path": path, "sha256": digest, "flows": {str(f): [str(w), str(e)] for f, (w, e) in flows.items()}}
            _dirty = True
    except Exception:  # noqa: BLE001
        logger.debug("workflow compile verdict not recorded", exc_info=True)


def forget(ckey: tuple) -> bool:
    """Drop this file's verdict and save at once (a recorded workflow that fails to compile at first
    use): the next restart compiles the file again and leaves it out if it still fails."""
    global _dirty
    key = _key(ckey)
    if key is None:
        return False
    try:
        with _lock:
            _load_unlocked(store_path())
            dropped = _entries.pop(key, None) is not None
            if dropped:
                _dirty = True
    except Exception:  # noqa: BLE001
        return False
    if dropped:
        flush()
    return dropped


def flush() -> None:
    """Write the recorded verdicts (atomically), dropping files that are gone."""
    global _dirty
    with _lock:
        if not _dirty or _store_path is None:
            return
        path = _store_path
        keep = {key: entry for key, entry in _entries.items() if os.path.isfile(str(entry.get("path") or ""))}
        payload = {"format": FORMAT, "fingerprint": compiler_fingerprint(), "entries": keep}
        _dirty = False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, path)
    except Exception as e:  # noqa: BLE001 - a cache: the next restart compiles again
        logger.warning("workflow compile verdicts not saved to %s (%s)", path, e)


def reset_for_tests() -> None:
    """Forget what was loaded (a test simulating a new process)."""
    global _store_path, _entries, _dirty, _fingerprint
    global _store_path_memo
    with _lock:
        _store_path, _entries, _dirty, _fingerprint = None, {}, False, None
        _store_path_memo = ("", None)
