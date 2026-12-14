from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GatewayStores:
    """Concrete durability stores used by a gateway host."""

    base_dir: Path
    run_store: Any
    ledger_store: Any
    artifact_store: Any
    command_store: Any
    command_cursor_store: Any


_run_index_mode: str = "trusted"  # `serve --run-index trusted|verify`; trusted by default (backlog 1195), verify re-checks every listing


def set_run_index_mode(mode: str, *, source: str = "serve") -> None:
    """Record `serve --run-index trusted|verify` for this process (read when a store is built)."""
    global _run_index_mode
    value = str(mode or "trusted").strip().lower()
    if value not in ("trusted", "verify"):
        raise ValueError(f"run index mode must be trusted or verify, not {mode!r}")
    _run_index_mode = value


def run_index_mode() -> str:
    return _run_index_mode


def build_file_stores(*, base_dir: Path) -> GatewayStores:
    """Create file-backed Run/Ledger/Artifact stores under base_dir.

    Contract: base_dir is owned by the gateway host process (durable control plane).
    """

    from abstractruntime import (
        FileArtifactStore,
        JsonFileCommandCursorStore,
        JsonFileRunStore,
        JsonlCommandStore,
        JsonlLedgerStore,
        OffloadingLedgerStore,
        OffloadingRunStore,
        ObservableLedgerStore,
    )

    base = Path(base_dir).expanduser().resolve()
    base.mkdir(parents=True, exist_ok=True)

    artifact_store = FileArtifactStore(base)
    # Run index mode (gateway load 2026-10-26, runtime 09d3b63): `verify` answers listings from the
    # directory scan and compares with the in-memory index (shadow; mismatches counted in
    # /api/health run_index), `trusted` answers from the index. `serve --run-index` sets it.
    run_store = OffloadingRunStore(JsonFileRunStore(base, trust_index=(run_index_mode() == "trusted")), artifact_store=artifact_store)
    ledger_store = OffloadingLedgerStore(ObservableLedgerStore(JsonlLedgerStore(base)), artifact_store=artifact_store)
    command_store = JsonlCommandStore(base)
    command_cursor_store = JsonFileCommandCursorStore(base / "commands_cursor.json")
    return GatewayStores(
        base_dir=base,
        run_store=run_store,
        ledger_store=ledger_store,
        artifact_store=artifact_store,
        command_store=command_store,
        command_cursor_store=command_cursor_store,
    )


def build_sqlite_stores(*, base_dir: Path, db_path: Path | None = None) -> GatewayStores:
    """Create SQLite-backed stores under base_dir.

    Note:
    - Artifacts remain file-backed (blobs on disk); the DB stores structured metadata/state.
    - The DB file defaults to `<base_dir>/gateway.sqlite3` when db_path is not provided.
    """

    from abstractruntime import (
        FileArtifactStore,
        ObservableLedgerStore,
        OffloadingLedgerStore,
        OffloadingRunStore,
        SqliteCommandCursorStore,
        SqliteCommandStore,
        SqliteDatabase,
        SqliteLedgerStore,
        SqliteRunStore,
    )

    base = Path(base_dir).expanduser().resolve()
    base.mkdir(parents=True, exist_ok=True)

    db_file = Path(db_path).expanduser().resolve() if db_path is not None else (base / "gateway.sqlite3")
    try:
        db_file.relative_to(base)
    except Exception as e:
        raise ValueError(
            "Invalid sqlite store configuration: db_path must be under base_dir.\n"
            f"  base_dir={base}\n"
            f"  db_path={db_file}\n"
            "\n"
            "If you set ABSTRACTGATEWAY_DB_PATH, it must point to a file under ABSTRACTGATEWAY_DATA_DIR.\n"
            "This prevents cross-wiring UAT/prod durable state."
        ) from e
    db = SqliteDatabase(db_file)

    artifact_store = FileArtifactStore(base)
    run_store = OffloadingRunStore(SqliteRunStore(db), artifact_store=artifact_store)
    ledger_store = OffloadingLedgerStore(ObservableLedgerStore(SqliteLedgerStore(db)), artifact_store=artifact_store)
    command_store = SqliteCommandStore(db)
    command_cursor_store = SqliteCommandCursorStore(db, consumer_id="gateway_runner")

    return GatewayStores(
        base_dir=base,
        run_store=run_store,
        ledger_store=ledger_store,
        artifact_store=artifact_store,
        command_store=command_store,
        command_cursor_store=command_cursor_store,
    )


def warm_json_run_store(stores: GatewayStores) -> None:
    """Build a file-backed run store's session/children indexes now (the
    gateway SERVICE's boot only: one scan, ~0.75-0.9 s at 20k runs), so the
    first chat does not pay for it. Other `build_file_stores` callers (admin
    cross-plane views, the backlog log writer) never warm."""
    from abstractruntime import JsonFileRunStore

    inner = stores.run_store.inner
    if not isinstance(inner, JsonFileRunStore):
        raise TypeError(f"warm_json_run_store needs a JSON file run store, got {type(inner).__name__}")
    started = time.perf_counter()
    inner.warm_session_index()
    logger.info("run store session index warmed in %.2fs (%s)", time.perf_counter() - started, stores.base_dir)


# Set when the gateway shuts down: a preparation still counting ends at its next ledger.
_ledger_metrics_stop = threading.Event()


def prepare_ledger_metrics(stores: GatewayStores) -> int:
    """Bring every ledger's counters up to date; returns how many ledgers were looked at.

    The conversation list shows each conversation's steps, tool calls and tokens, which the file store keeps
    beside each ledger. Done at the service's boot, the first list after a start reads them; left to that
    list, it would count every ledger that changed while the gateway was stopped, and after an upgrade to
    this version every ledger there is. A store without prepared counters (SQLite computes them in SQL) has
    nothing to do."""
    prepare = getattr(stores.ledger_store, "prepare_metrics", None)
    if not callable(prepare):
        return 0
    started = time.perf_counter()
    try:
        seen = int(prepare(should_stop=_ledger_metrics_stop.is_set) or 0)
    except Exception:  # noqa: BLE001 - an optimisation: a listing counts what it needs itself
        logger.warning("ledger counters could not be prepared (%s); listings count what they show", stores.base_dir, exc_info=True)
        return 0
    logger.info("ledger counters prepared for %d ledgers in %.2fs (%s)", seen, time.perf_counter() - started, stores.base_dir)
    return seen


def prepare_ledger_metrics_in_background(stores: GatewayStores) -> threading.Thread:
    """`prepare_ledger_metrics` on its own daemon thread. It is NOT one of the warms the boot's rehydration
    waits for (`run_store_warms_in_progress`): on its first run after an upgrade it parses every ledger there
    is, and another account's runner must not wait for that."""
    t = threading.Thread(target=prepare_ledger_metrics, args=(stores,), name="ledger-counters", daemon=True)
    t.start()
    return t


def stop_ledger_metrics_preparation() -> None:
    """The gateway is shutting down: end preparations at their next ledger."""
    _ledger_metrics_stop.set()


def allow_ledger_metrics_preparation() -> None:
    """A gateway service starts (again, in one process: tests, an in-process restart)."""
    _ledger_metrics_stop.clear()


# Warms started by `warm_json_run_store_in_background` (a service build), newest last; finished ones are
# dropped at the next start. Read by `wait_for_run_store_warms` (tests, a caller that needs them done).
_warm_threads: list[threading.Thread] = []
_warm_threads_lock = threading.Lock()


def warm_json_run_store_in_background(stores: GatewayStores) -> threading.Thread:
    """`warm_json_run_store` on its own daemon thread, so a service build does not wait for the scan.

    The scan (1.3-1.6 s at 15,600 runs on the measuring machine, a quarter of the operator's runtime build)
    used to run inside the build, and every request of that person waited for it, the workflow
    catalog included, which never reads the runs. The store's indexes are lazy and locked (a listing
    that arrives first builds them itself, the warm then finds them built), so warming them beside the
    first requests changes no answer: it only moves the scan off the build."""
    inner = stores.run_store.inner
    from abstractruntime import JsonFileRunStore

    if not isinstance(inner, JsonFileRunStore):
        raise TypeError(f"warm_json_run_store needs a JSON file run store, got {type(inner).__name__}")

    def _run() -> None:
        try:
            warm_json_run_store(stores)
        except Exception:  # noqa: BLE001 - an optimisation: the first listing builds the indexes itself
            logger.warning("run store index warm failed (%s); the first listing builds it", stores.base_dir, exc_info=True)
        # After the indexes, and on a thread of its own: the conversation list's counters (see the function).
        prepare_ledger_metrics_in_background(stores)

    t = threading.Thread(target=_run, name="run-store-warm", daemon=True)
    with _warm_threads_lock:
        _warm_threads[:] = [w for w in _warm_threads if w.is_alive()]
        _warm_threads.append(t)
    t.start()
    return t


def run_store_warms_in_progress() -> int:
    """How many background warms are still scanning (the boot's rehydration waits for them)."""
    with _warm_threads_lock:
        return sum(1 for t in _warm_threads if t.is_alive())


def wait_for_run_store_warms(timeout_s: float = 60.0) -> bool:
    """Wait for every background warm started so far; True when all are done."""
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    with _warm_threads_lock:
        pending = list(_warm_threads)
    for t in pending:
        t.join(timeout=max(0.0, deadline - time.monotonic()))
    return not any(t.is_alive() for t in pending)
