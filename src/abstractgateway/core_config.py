"""THE ONE DOOR to AbstractCore-owned configuration.

TWO ENTRY POINTS, ONE STORE. AbstractCore and AbstractGateway are the two entry
points to the framework. Where AbstractCore holds a configuration value, that
value is the single source of truth and the Gateway holds no copy of it: the
Gateway reads and writes it THROUGH this module, and surfaces it alongside the
configuration that is the Gateway's own.

ONE PATH, NOT TWO (operator ruling 2026-08-01). The store this module resolves
is THE AbstractCore store -- the very path AbstractCore's own configuration
layer resolves by default (`~/.abstractcore/config/abstractcore.json`,
honouring `ABSTRACTCORE_CONFIG_FILE` / `ABSTRACTCORE_CONFIG_DIR`) -- obtained
from AbstractCore's own resolver through
`config_facade.capability_default_config_path`, never re-derived here. The
Gateway used to keep a SECOND base of its own at `<data_dir>/config/
abstractcore.json` whenever user auth was on; that store is RETIRED. It made
`abstractcore config defaults` and the Gateway grid disagree about provider,
model and reasoning on the same machine, which is exactly what the ruling
forbids: "modifying values from the gateway/consoles must just change the value
AT THE SOURCE (in core)". A legacy file is merged into the Core store and
renamed on startup -- see `core_config_migration.py`.

WHAT STAYS LAYERED. Per-USER overlay files (`<user runtime>/config/
abstractcore.json`) are Gateway-proper and unchanged: they sit ON TOP of the one
Core base, and an absent overlay still means "this user overrides nothing", so
the admin-default-inheritance contract holds. The gateway ROOT is not a scope:
an admin write is a write to the source.

PROVIDER PROFILES FOLLOW THE SAME RULING. A provider endpoint profile is
provider configuration, so it is Core-owned: profiles created from EITHER
console land in Core's `provider_profiles` (`provider_endpoint_profiles.py`
backs the gateway-root store onto this seam). Gateway-only scoping remains
possible for per-user overlays alone.

WHAT IS CORE-OWNED. These domains live in AbstractCore's config store
(`~/.abstractcore/config/abstractcore.json`, plus the per-user overlay a
multi-user Gateway layers on top) and are reachable only through the functions
here:

  - capability route defaults -- the default provider/model/base_url for every
    routable capability (`output.text`, `output.image.text_to_image`,
    `output.voice`, `input.voice`, `embedding.text`, ...)
  - the reasoning effort carried on the text-generation route
  - plugin/provider options carried on a route (voice, profile, language, ...)
  - provider API keys held in the Core config file
  - the host's mail connection (the `email` section: IMAP/SMTP host, port,
    username, folder, and the env var a password is read from)
  - the maintenance-triage LLM settings (the `maintenance` section)

WHAT IS GATEWAY-PROPER stays out of this module: endpoint profiles, auth tokens
and principals, the bundle/workflow registry, workspaces, run policies and
retention, and integrations. Those have no AbstractCore representation and the
Gateway is their authority.

THE CONTRACT this module keeps:

  - READ-THROUGH. Every read resolves from the store. `config_signature()`
    fingerprints the files a payload derives from so a caller can tell, for the
    cost of a `stat`, whether a re-read is warranted.
  - THE SEED IS PER INSTALL, NOT PER SCOPE. AbstractCore seeds its recommended
    capability routes into a config file that has never existed, so a fresh
    install works out of the box, and the payload carries `seeded` as the
    provenance of those rows. The Gateway's per-principal stores are OVERLAYS
    on top of that install, and an absent overlay means "this scope overrides
    nothing" -- never "a fresh install of its own". See
    `_load_configured_routes_from_core_config`.
  - WRITE-THROUGH, FIELD-PRESERVING. A write persists to the same store the
    `abstractcore config` CLI and the AbstractCore console-TUI write. A write
    that names only some fields of a route preserves the fields it did not name,
    so setting a provider through one entry point never discards a reasoning
    effort set through the other.
  - SPLIT-SERVER POSTURE. With `ABSTRACTCORE_SERVER_BASE_URL` set, the store
    lives behind an HTTP boundary on the AbstractCore server: reads and writes
    proxy there, `config_signature()` returns ``None`` because there is no file
    to stat, and the write path's push to the live runtime is the freshness
    mechanism. Field preservation holds across that boundary too -- a write
    resolves the merge against the row the server serves and sends the whole
    resolved row, so a remote save keeps exactly what a local save keeps.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple

# Boundary rule: Gateway imports AbstractRuntime, never AbstractCore directly.
# AbstractCore config management is reached through the Runtime config facade.
# This module is the ONLY Gateway module that may import it.
from abstractruntime.integrations.abstractcore import config_facade

# AbstractCore's error for a settings file it cannot parse (not JSON, or not an object): the one AbstractCore name
# the gateway imports, an exception type (no config/LLM/tool surface; the runtime's config facade does not re-export
# it). The readers below let it through to app.py's 503 that names the file, never into "no default configured".
from abstractcore.config import ConfigParseError as CoreConfigParseError  # noqa: E402

# THE TEXT-GENERATION ROUTE, BY NAME. `output.text` is the canonical read;
# AbstractCore canonicalizes it to the storage key `input.text`, which stays
# readable so a config carrying only the storage key still resolves.
TEXT_ROUTE_KEY = "output.text"
TEXT_ROUTE_STORAGE_KEY = "input.text"
TEXT_ROUTE_KEYS: Tuple[str, ...] = (TEXT_ROUTE_KEY, TEXT_ROUTE_STORAGE_KEY)

# The fields a capability route row carries. `_ROUTE_FIELDS` is what a
# field-preserving write merges over.
_ROUTE_FIELDS: Tuple[str, ...] = ("provider", "model", "base_url", "reasoning")


def normalize_speculation_control(value: Any) -> Any:
    """Validate request controls through Core, retaining explicit Off and partial depth overrides."""
    return config_facade.normalize_speculation_control(value)


def gateway_capability_defaults_payload(*, base_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Return execution-host capability defaults through the Gateway control plane.

    Gateway is not the persistence owner for these defaults. In embedded/local
    deployments it edits the local AbstractCore config. In split deployments it
    proxies to the configured AbstractCore server.
    """

    core_base_url = core_server_base_url()
    if core_base_url:
        try:
            payload = _core_server_json("GET", "/config/capability-defaults")
            payload.setdefault("authority", "abstractcore.server")
            payload.setdefault("writable", True)
            payload.setdefault("source", "abstractcore.server")
            return _apply_scoped_core_defaults(payload, base_dir=base_dir)
        except Exception as exc:
            payload = {
                "ok": False,
                "authority": "abstractcore.server",
                "writable": False,
                "routes": [],
                "errors": [str(exc)],
                "config_hint": "Gateway is configured to use a remote AbstractCore server; capability defaults must be read from that execution host.",
            }
            return _apply_scoped_core_defaults(payload, base_dir=base_dir)

    # ONE BASE, ALWAYS THE CORE STORE. Whether user auth is on changes which
    # OVERLAY applies on top, never which store is underneath.
    return _apply_scoped_core_defaults(_local_core_payload(), base_dir=base_dir)


def capability_defaults_config_signature(*, base_dir: Optional[Path] = None) -> Optional[tuple]:
    """A cheap (path, mtime_ns, size) fingerprint of every FILE the capability
    defaults payload is derived from. ``None`` when the payload is not
    file-backed (a split AbstractCore server owns it).

    ONE STORE, TWO WRITERS. The Gateway's PUT/DELETE routes are not the only
    supported way to set a default: `abstractcore config set-default <route>
    --provider ... --model ...` and AbstractCore's console-TUI write the very
    same file directly -- that IS entry point (a) of the operator's ruling. The
    execution host pushes a COPY of this payload into the live runtime, and
    once it has, `resolve_capability_default_route` no longer falls through to
    disk for ANY route: unconfigured rows arrive as an explicit
    ``source: "not_configured"``, which short-circuits the config-file read it
    would otherwise do. So without a freshness check an out-of-band write is
    invisible to the running host until the next Gateway write or a restart --
    the two entry points would disagree, which is exactly what the ruling
    forbids.

    A `stat` reads no content, so the host can afford one per run (~24us
    measured for the whole signature); the payload is only re-derived when a
    file actually changed. It is deliberately NOT a TTL: a TTL pays the parse
    on a timer whether or not anything moved, and still lies for the length of
    the window.

    RESOLVING THE PATHS MUST NOT COST A PARSE. Locating the AbstractCore store
    through the LOADING facade call cost a full read of it -- 133us of JSON
    parse plus env application, on every run -- so the check that exists to
    avoid re-reading the file re-read it first. `capability_default_config_path`
    answers the same question at stat cost (~24us for the whole signature).
    """

    paths: list[Path] = []

    def _add(value: Any) -> None:
        if not value:
            return
        try:
            candidate = Path(str(value)).expanduser()
        except Exception:
            return
        if not any(_same_path(candidate, seen) for seen in paths):
            paths.append(candidate)

    if core_server_base_url():
        # The store lives behind an HTTP boundary; there is no file to stat and
        # a per-run GET is the starvation lever this whole design avoids. The
        # write routes' push stays the freshness mechanism there.
        return None

    try:
        # The PATH resolver, not the loading one: this runs per run, and asking
        # for the location by building a manager re-read and re-parsed the very
        # file the fingerprint exists to avoid re-reading.
        _add(config_facade.capability_default_config_path())
    except Exception:
        pass
    _add(_scoped_core_config_path(base_dir))

    signature: list[tuple] = []
    for path in paths:
        try:
            st = path.stat()
            signature.append((str(path), st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            # Absent is a state too: creating the file must count as a change.
            signature.append((str(path), None, None))
        except Exception:
            signature.append((str(path), "unreadable", None))
    return tuple(signature)


def save_gateway_capability_default(
    kind: str,
    modality: Optional[str] = None,
    *,
    task: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    reasoning: Optional[str] = None,
    options: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Persist one capability route through AbstractCore, preserving unnamed fields.

    AbstractCore stores a route as a whole row, so a write that named only
    `provider` and `model` would clear every other field of that row. The
    Gateway console edits provider/model and leaves reasoning to the
    `abstractcore config set-default --reasoning` entry point, so a save must
    merge over the stored row rather than replace it -- otherwise the two entry
    points overwrite each other and the store stops being one truth.

    Pass a field explicitly to change it; pass `""` to clear it.
    """

    if modality is None:
        kind, modality = _split_route(kind)
        if "." in str(modality):
            modality, task = str(modality).split(".", 1)

    body = {
        "provider": _clean(provider),
        "model": _clean(model),
        "base_url": _clean(base_url),
        "reasoning": _clean(reasoning),
        "options": dict(options or {}) if isinstance(options, dict) else {},
    }

    scoped_config_path = _writable_scoped_core_config_path(base_dir)
    if scoped_config_path is not None:
        merged = _merge_over_stored_route(
            body,
            kind,
            modality,
            task=task,
            config_file=scoped_config_path,
            provider=provider,
            model=model,
            base_url=base_url,
            reasoning=reasoning,
            options=options,
        )
        _save_core_config_route(
            scoped_config_path,
            kind,
            modality,
            task=task,
            provider=merged["provider"],
            model=merged["model"],
            base_url=merged["base_url"],
            reasoning=merged["reasoning"],
            options=merged["options"],
        )
        return gateway_capability_defaults_payload(base_dir=base_dir)

    if core_server_base_url():
        # THE SPLIT STORE IS STILL ONE STORE. The row lives behind an HTTP
        # boundary, so the merge is resolved here against what the server
        # currently serves and the fully-resolved row is what goes over the
        # wire: a field this save did not name arrives carrying its stored
        # value, and a cleared field arrives as `""`. A remote save then
        # preserves exactly what a local save preserves, whichever merge rule
        # the AbstractCore server on the far side happens to apply.
        merged = _merge_over_stored_route(
            body,
            kind,
            modality,
            task=task,
            config_file=None,
            provider=provider,
            model=model,
            base_url=base_url,
            reasoning=reasoning,
            options=options,
        )
        remote_body = {field: (merged.get(field) or "") for field in _ROUTE_FIELDS}
        remote_body["options"] = dict(merged.get("options") or {})
        suffix = f"/{task}" if _clean(task) else ""
        payload = _core_server_json("PUT", f"/config/capability-defaults/{kind}/{modality}{suffix}", remote_body)
        payload.setdefault("authority", "abstractcore.server")
        payload.setdefault("writable", True)
        return payload

    merged = _merge_over_stored_route(
        body,
        kind,
        modality,
        task=task,
        config_file=None,
        provider=provider,
        model=model,
        base_url=base_url,
        reasoning=reasoning,
        options=options,
    )
    if not config_facade.set_capability_default(
        kind,
        modality,
        task=task,
        provider=merged["provider"],
        model=merged["model"],
        base_url=merged["base_url"],
        reasoning=merged["reasoning"],
        options=merged["options"],
    ):
        raise ValueError(f"Failed to set capability default {kind}.{modality}")
    return _local_core_payload()


def _merge_over_stored_route(
    body: Dict[str, Any],
    kind: str,
    modality: str,
    *,
    task: Optional[str],
    config_file: Optional[Path],
    provider: Any,
    model: Any,
    base_url: Any,
    reasoning: Any,
    options: Any,
) -> Dict[str, Any]:
    """Fill the fields a save did not name from the currently stored route.

    A field the caller passed -- including an explicit empty string, which means
    "clear it" -- always wins. Only ``None`` (the field was not named at all)
    falls back to the stored value.
    """

    named = {
        "provider": provider is not None,
        "model": model is not None,
        "base_url": base_url is not None,
        "reasoning": reasoning is not None,
    }
    if all(named.values()) and options is not None:
        return dict(body)

    stored = _stored_route_row(kind, modality, task=task, config_file=config_file)
    merged = dict(body)
    for field in _ROUTE_FIELDS:
        if not named[field]:
            merged[field] = _clean(stored.get(field))
    if options is None:
        stored_options = stored.get("options")
        merged["options"] = dict(stored_options) if isinstance(stored_options, dict) else {}
        old_provider = str(stored.get("provider") or "").strip().lower()
        if named["provider"] and old_provider and old_provider != str(provider or "").strip().lower():
            # A save that moves the route to another provider and names no options drops the old
            # engine's speculation REQUEST (an MLX route's `speculation: native_mtp`; `false` is
            # valid everywhere and kept, like every other option): AbstractCore's
            # `options_after_provider_change` rule (0.7.0 end-to-end: an LM Studio text route
            # kept the MLX tier's MTP options).
            if "speculation" in merged["options"] and merged["options"]["speculation"] is not False:
                merged["options"].pop("speculation")
    return merged


def _stored_route_row(
    kind: str,
    modality: str,
    *,
    task: Optional[str],
    config_file: Optional[Path],
) -> Dict[str, Any]:
    """The route row as AbstractCore currently stores it, or `{}`.

    Only a row AbstractCore actually persists for THIS route counts. A row the
    store derives from another route -- `input.image` answered by `input.text`,
    say -- is marked `covered_by` and is skipped: merging over a derivation
    would persist it, turning coverage that follows the text route into a frozen
    copy of whatever it said at save time.
    """

    suffix = f".{_clean(task)}" if _clean(task) else ""
    wanted = f"{str(kind).strip().lower()}.{str(modality).strip().lower()}{suffix}"
    try:
        if config_file is not None:
            rows = config_facade.list_capability_defaults(config_file=config_file, apply_env=False)
        elif core_server_base_url():
            # Split deployment: the store the write lands in is the server's,
            # so the row the write merges over must come from the server too.
            payload = _core_server_json("GET", "/config/capability-defaults")
            rows = payload.get("routes") if isinstance(payload, dict) else None
            rows = rows if isinstance(rows, list) else []
        else:
            rows = config_facade.list_capability_defaults()
    except Exception as exc:
        # `{}` MEANS "no such row", NOT "could not look". The caller merges the
        # save over whatever comes back, so answering `{}` to a failed READ makes
        # every field the save does not name look absent — and the merge then
        # clears settings nobody touched. A full disk is enough to trigger it
        # (AbstractCore now raises OSError rather than degrading to defaults, and
        # this handler used to swallow that too).
        #
        # There is no safe merge over an unknown baseline, so refuse.
        raise RuntimeError(
            f"could not read the stored route {wanted} before saving it: {exc}. "
            "Refusing to merge over an unknown baseline — nothing was written."
        ) from exc
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("key") or "").strip().lower() != wanted:
            continue
        if str(row.get("source") or "").strip() == "not_configured":
            return {}
        if row.get("covered_by"):
            return {}
        return dict(row)
    return {}


def clear_gateway_capability_default(
    kind: str,
    modality: Optional[str] = None,
    *,
    task: Optional[str] = None,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    if modality is None:
        kind, modality = _split_route(kind)
        if "." in str(modality):
            modality, task = str(modality).split(".", 1)

    scoped_config_path = _writable_scoped_core_config_path(base_dir)
    if scoped_config_path is not None:
        _clear_core_config_route(scoped_config_path, kind, modality, task=task)
        return gateway_capability_defaults_payload(base_dir=base_dir)

    if core_server_base_url():
        suffix = f"/{task}" if _clean(task) else ""
        payload = _core_server_json("DELETE", f"/config/capability-defaults/{kind}/{modality}{suffix}")
        payload.setdefault("authority", "abstractcore.server")
        payload.setdefault("writable", True)
        return payload

    if not config_facade.clear_capability_default(kind, modality, task=task):
        suffix = f".{task}" if _clean(task) else ""
        raise ValueError(f"Failed to clear capability default {kind}.{modality}{suffix}")
    return _local_core_payload()


def apply_recommended_gateway_capability_defaults(
    *,
    only: Optional[list] = None,
    force: bool = False,
    dry_run: bool = False,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Apply AbstractCore's recommended capability routes to the store the
    console edits, and return the report alongside the refreshed grid.

    ONE ACTION, ONE DECISION-MAKER. Which routes get written, which are kept
    because the operator configured them differently, and which already match
    is AbstractCore's call (`apply_recommended_capability_defaults`); the
    Gateway only chooses WHICH STORE -- the same choice every other write here
    makes: the per-principal/runtime overlay when user auth is on, otherwise
    the install store.

    NOT SUPPORTED over the split-server boundary: the AbstractCore server would
    have to expose the action itself, and quietly applying it to the Gateway's
    own (unused) local store instead would write to the wrong machine.
    """

    if core_server_base_url():
        raise RuntimeError(
            "Capability defaults live on a remote AbstractCore server; run "
            "`abstractcore config apply-recommended` on that execution host."
        )

    scoped_config_path = _writable_scoped_core_config_path(base_dir)
    # The routes THIS scope overrides, read before the apply: every other key
    # is inherited from the gateway store below the overlay.
    own_keys = set(_load_configured_routes_from_core_config(scoped_config_path)) if scoped_config_path is not None else None
    report = config_facade.apply_recommended_capability_defaults(
        only=list(only) if only else None,
        force=bool(force),
        dry_run=bool(dry_run),
        config_file=scoped_config_path,
        apply_env=scoped_config_path is None,
    )
    if not only or "text" in [str(x) for x in only]:
        report = _apply_installed_text_engine_to_report(report, dry_run=bool(dry_run), base_dir=base_dir)
    payload = dict(gateway_capability_defaults_payload(base_dir=base_dir))
    if own_keys is not None:
        report = _stamp_inherited_route_unavailable(report, own_keys=own_keys, grid=payload.get("routes"))
    payload["applied_recommended"] = report
    return payload


def _apply_installed_text_engine_to_report(report: Any, *, dry_run: bool, base_dir: Optional[Path]) -> Any:
    """0958 in "Use recommended": a text route that AbstractCore set (or left) at its pick whose engine
    is missing here is written with the installed-engine pick instead; the report row says so."""
    if not isinstance(report, dict) or not isinstance(report.get("routes"), list):
        return report
    text = next((e for e in report["routes"] if isinstance(e, dict) and e.get("key") == "input.text" and e.get("action") in {"apply", "overwrite", "already"}), None)
    if text is None or not _rule_may_apply(((text.get("after") or {}) if isinstance(text.get("after"), dict) else {}).get("provider")):
        return report
    found = _text_pick_with_installed_engine()
    if not found:
        return report
    core, pick = found["core"], found["pick"]
    core_pair = (str(core.get("route_provider") or core.get("provider") or ""), str(core.get("route_model") or core.get("artifact") or ""))
    routes = []
    wrote = False
    for entry in report["routes"]:
        e = dict(entry) if isinstance(entry, dict) else entry
        if isinstance(e, dict) and e.get("key") == "input.text" and e.get("action") in {"apply", "overwrite", "already"}:
            after = e.get("after") if isinstance(e.get("after"), dict) else {}
            if (str(after.get("provider") or ""), str(after.get("model") or "")) == core_pair:
                if not dry_run and not wrote:
                    save_gateway_capability_default("input", "text", provider=pick["route_provider"], model=pick["route_model"], base_url="", base_dir=base_dir)
                    wrote = True
                e["after"] = dict(after, provider=pick["route_provider"], model=pick["route_model"])
                e["action"] = "overwrite" if e.get("action") == "already" else e.get("action")
                e["changed"] = True
                e["download"] = {"provider": pick["provider"], "artifact": pick["artifact"]}
                e["installed_engine"] = {"because": pick["chosen_because"], "instead_of": {"provider": core_pair[0], "model": core_pair[1]}}
        routes.append(e)
    return dict(report, routes=routes)


INHERITED_ROUTE_NOTE = "inherited from the gateway store (admin)"


def _stamp_inherited_route_unavailable(report: Any, *, own_keys: set, grid: Any) -> Any:
    """Flag the broken routes a per-user apply could not see.

    AbstractCore plans against the file it is given -- here the user's overlay
    -- so a route the user INHERITS from the gateway store is `before: {}` in
    the report, even when the merged grid (overlay over store) flags it
    `route_unavailable`. Without this the grid said "cannot run here" while the
    apply report called the route empty, and nothing said why `force` left it.

    Only rows this apply did NOT change are stamped: a written recommendation
    now overrides the inherited route for this user. The stamp carries
    `inherited: true` and a note, because only an admin can change the store
    route; the report never offers or claims to clear it (AbstractCore clears
    only a route it planned as broken, which an inherited one never is).
    """

    if not isinstance(report, dict) or not isinstance(report.get("routes"), list):
        return report
    flags: Dict[str, Dict[str, Any]] = {}
    for row in grid if isinstance(grid, list) else []:
        if isinstance(row, dict) and isinstance(row.get("route_unavailable"), dict):
            flags.setdefault(_row_key(row), row["route_unavailable"])
    routes = []
    for entry in report["routes"]:
        key = entry.get("key") if isinstance(entry, dict) else None
        if key and key not in own_keys and not entry.get("changed") and key in flags:
            entry = dict(entry, route_unavailable=dict(flags[key], inherited=True, note=INHERITED_ROUTE_NOTE))
        routes.append(entry)
    return dict(report, routes=routes)


def capability_default_rows(*, base_dir: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Every capability route the store carries, keyed by route key."""

    payload = gateway_capability_defaults_payload(base_dir=base_dir)
    rows = payload.get("routes") if isinstance(payload, dict) else None
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = _row_key(row)
        if key and key not in out:
            out[key] = dict(row)
    return out


def text_route_provider_warnings(
    kind: str,
    modality: Optional[str] = None,
    *,
    task: Optional[str] = None,
    provider: Optional[str] = None,
) -> list[str]:
    """Warn (never refuse) when a TEXT route names a provider Core cannot build.

    ACCEPT-AND-WARN, deliberately. Refusing unknown names would break every
    plugin/media backend (`mlx-gen`, `supertonic`, `faster-whisper`, ...) and
    every endpoint profile added after this process started, and a config store
    that rejects values its own runtime accepts is worse than one that does not
    check. But a TEXT route is different: AbstractCore has a closed registry
    for those, so an unrecognized name there is almost always a typo the
    operator should learn about NOW rather than at the first run.

    Silence is the failure mode of choice: an unavailable registry, a non-text
    route, or an `endpoint:<profile>` reference all return `[]`.
    """

    name = _clean_lower(provider)
    if not name:
        return []
    try:
        route_kind, route_modality = (kind, modality) if modality is not None else _split_route(kind)
    except Exception:
        return []
    route_key = f"{str(route_kind).strip().lower()}.{str(route_modality).strip().lower()}"
    if task or route_key not in TEXT_ROUTE_KEYS:
        return []
    if name.startswith("endpoint:"):
        # A profile reference; profiles are Gateway/Core data, not registry ids.
        return []
    try:
        known = [str(p).strip().lower() for p in config_facade.list_llm_provider_names()]
    except Exception:
        return []
    if not known or name in known:
        return []
    return [
        f"Provider {name!r} is not a known AbstractCore text provider "
        f"(available: {', '.join(sorted(known))}). It was saved, but text runs using this "
        "default will fail until it names a real provider or an existing endpoint profile "
        "(endpoint:<id>)."
    ]


def core_text_provider_names() -> list:
    """The provider ids AbstractCore can build a TEXT client for (its provider registry, names only:
    nothing is probed); `[]` when the registry cannot be read (Runtime `config_facade`)."""

    return [str(name) for name in config_facade.list_llm_provider_names()]


def text_default(*, base_dir: Optional[Path] = None) -> Dict[str, Any]:
    """The execution host's text-generation default, read BY NAME.

    Returns `{"provider", "model", "base_url", "reasoning", "source", "key"}`
    with `None` for anything the store does not carry. `base_url` is the
    route's own endpoint (e.g. an LM Studio on another machine); the execution
    host builds the default text client against it, so a run that uses the
    default reaches that endpoint and not the provider's built-in address. The canonical key `output.text`
    answers first and the storage key `input.text` second, so a config that
    carries only the storage key still resolves; `source` names which key
    answered, so a run's evidence says where its default came from.
    """

    out: Dict[str, Any] = {
        "provider": None, "model": None, "base_url": None, "reasoning": None, "source": None, "key": None,
    }
    try:
        payload = gateway_capability_defaults_payload(base_dir=base_dir)
    except CoreConfigParseError:
        raise  # an unreadable settings file is the 503 that names it, never "no default configured"
    except Exception:
        return out
    rows = payload.get("routes") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return out
    by_key: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = _row_key(row)
        if key and key not in by_key:
            by_key[key] = row
    for wanted in TEXT_ROUTE_KEYS:
        row = by_key.get(wanted)
        if not isinstance(row, dict):
            continue
        if str(row.get("source") or "").strip() == "not_configured":
            continue
        provider = _clean_lower(row.get("provider"))
        model = _clean(row.get("model"))
        reasoning = _clean_lower(row.get("reasoning"))
        base_url = _clean(row.get("base_url"))
        if not (provider or model or reasoning):
            continue
        origin = str(row.get("source") or payload.get("authority") or "abstractcore_config")
        return {
            "provider": provider,
            "model": model,
            "base_url": base_url,
            "reasoning": reasoning,
            "source": f"{origin}:{wanted}",
            "key": wanted,
        }
    return out


def reasoning_default(*, base_dir: Optional[Path] = None) -> Optional[str]:
    """The reasoning effort configured on the text-generation route, or `None`.

    `None` means no effort is configured, and the execution host sends no
    reasoning parameter at all.
    """

    return text_default(base_dir=base_dir).get("reasoning")


def capability_default_specs() -> Dict[str, Dict[str, Any]]:
    """The catalog of routable capabilities AbstractCore knows about."""

    return config_facade.capability_default_specs()


# ---------------------------------------------------------------------------
# Model WEIGHTS -- the same seam, one question further down
# ---------------------------------------------------------------------------
#
# A capability route says WHICH model; these say whether that model's weights
# are on the execution host and how to fetch them when they are not. It belongs
# behind this door for the same reason the routes do: AbstractCore owns the
# answer (`abstractcore.config.model_materializer`), the Gateway surfaces it,
# and a second opinion -- a Gateway-side `shutil.which("ollama")` -- is exactly
# the drift this seam exists to prevent.
#
# WHY THE PAYLOAD IS BUILT FROM `gateway_capability_defaults_payload` AND NOT
# FROM A SECOND CONFIG READ: the Gateway resolves routes across three scopes
# (install, gateway runtime, principal). Annotating a fresh local-config read
# would answer about a DIFFERENT store than the grid renders, so the
# availability column and the provider/model columns would disagree on exactly
# the multi-user deployments where it matters most.


def _mark_recommended_route_gaps(plan: Dict[str, Any], rows: list) -> Dict[str, Any]:
    """Split the recommended set into ADVICE and GAPS -- through the seam.

    WHOSE PROBLEM IS AN ABSENT RECOMMENDED MODEL? Only an EMPTY route's.
    `recommended_model_plan()` answers exactly one question -- "is the starter
    kit on this disk?" -- and a console that rendered that answer raw told an
    operator who had deliberately routed `input.text` at their own model that a
    model was missing, in error red, on every visit. The only way to clear it
    was to install the model they had chosen against, so it never cleared.

    WHICH ROWS: the GATEWAY-RESOLVED ones, for the same reason the availability
    annotation rides them (see the note above `gateway_model_availability_payload`).
    A route answered by a principal or gateway-runtime overlay is answered, and
    a fresh read of the install store would not know it.

    WHOSE JUDGEMENT: AbstractCore's, through `config_facade`. "Is this route
    answered?" reads four fields Core itself decorates the rows with
    (`covered_by`, `covered_by_tasks`, `inherits_broad`, plus a value of its
    own); re-deriving that here is exactly the drift this seam exists to
    prevent, and the CLI and the AbstractCore console read the same answer.
    """

    return config_facade.mark_recommended_route_gaps(plan, rows)


# ---------------------------------------------------------------------------
# 0958: recommend a text engine that is installed here
# ---------------------------------------------------------------------------
#
# AbstractCore's portable text pick off Apple silicon is LM Studio (operator ruling 2026-08-01). On a
# headless Linux server LM Studio is not installed (a desktop app), while llama.cpp is (the installer
# puts its CUDA or CPU build in): the setup guide recommended an engine that cannot answer, and the
# fresh-install defaults pointed `input.text` at it. The gateway keeps AbstractCore's pick wherever its
# engine runs; only when the plan says the pick's engine is missing AND llama.cpp is installed does it
# recommend a GGUF build that fits this computer, through llama.cpp (AbstractCore's `huggingface`
# provider), naming the original pick as the alternative. The engine-aware pick itself belongs in
# AbstractCore (separate item); this is the gateway's half.

TEXT_ROUTES = ("input.text", "output.text")
# The local engine behind a text provider id (AbstractCore's engine inventory ids).
PROVIDER_ENGINE = {"lmstudio": "lmstudio", "ollama": "ollama", "mlx": "mlx"}
ENGINE_LABEL = {"lmstudio": "LM Studio", "ollama": "Ollama", "mlx": "MLX"}
LLAMACPP_ENGINE = "llamacpp"
GGUF_PROVIDER = "huggingface"
GGUF_QUANT = ":Q4_K_M"


def _engine_installed(engine_id: str) -> Optional[bool]:
    """True/False from AbstractCore's engine inventory (no probe), None when it cannot be read."""
    try:
        inv = config_facade.engine_inventory(probe=False)
    except Exception:
        return None
    for row in (inv.get("engines") if isinstance(inv, dict) else None) or []:
        if isinstance(row, dict) and row.get("id") == engine_id:
            return bool(row.get("installed"))
    return None


SERVER_ENGINES = ("lmstudio", "ollama")


def stamp_server_engine_missing(payload: Any) -> Any:
    """A CONFIGURED route on a server engine (LM Studio, Ollama) that this computer has not installed
    is not "configured": every call to it fails ("Circuit breaker open for LMStudioProvider", OVH
    8443, 2026-10-29). AbstractCore's `engine_missing` covers in-process engines only, so the gateway
    stamps the same shape {engine, name, reason, install, engine_row} from the engine inventory; the
    console then shows "engine missing" with the Providers tab's Install, never a green "configured".
    One inventory read; a route already flagged by AbstractCore is left as it is."""
    if not isinstance(payload, dict) or not isinstance(payload.get("routes"), list):
        return payload
    rows = payload["routes"]
    wanted = {str((r or {}).get("provider") or "") for r in rows if isinstance(r, dict) and (r.get("provider") and r.get("model"))}
    engines = [e for e in SERVER_ENGINES if e in {PROVIDER_ENGINE.get(p) for p in wanted}]
    if not engines:
        return payload
    missing = {e for e in engines if _engine_installed(e) is False}
    if not missing:
        return payload
    out = []
    for r in rows:
        engine = PROVIDER_ENGINE.get(str((r or {}).get("provider") or "")) if isinstance(r, dict) else None
        if engine in missing and r.get("model") and not r.get("engine_missing") and not r.get("route_unavailable"):
            label = ENGINE_LABEL.get(engine, engine)
            r = dict(r, engine_missing={"engine": engine, "name": label, "engine_row": engine, "install": "",
                                         "reason": f"{label} is not installed on this computer, so this route cannot answer"})
        out.append(r)
    return dict(payload, routes=out)


def _family(model_id: Any) -> str:
    """`qwen3.5-9b` -> `qwen`, `qwen/qwen3.5-9b@q4_k_m` -> `qwen`, `llama-3.2-1b` -> `llama`."""
    import re as _re

    text = str(model_id or "").lower().split("/")[-1]
    m = _re.match(r"[a-z]+", text)
    return m.group(0) if m else ""


def _pick_engine_missing(rec: Dict[str, Any]) -> bool:
    """AbstractCore flags `engine_missing` for in-process engines only; a server engine (LM Studio,
    Ollama) shows as `status: unknown` with "the `lms` CLI is not installed" (OVH, 2026-10-29), so the
    engine inventory decides for those."""
    if rec.get("engine_missing"):
        return True
    engine = PROVIDER_ENGINE.get(str(rec.get("route_provider") or rec.get("provider") or ""))
    return bool(engine) and _engine_installed(engine) is False


def installed_text_engine_pick(rec: Any, *, catalog: Optional[Dict[str, Any]] = None, llamacpp_installed: Optional[bool] = None) -> Optional[Dict[str, Any]]:
    """The recommendation to show instead of `rec` (a text row of AbstractCore's plan whose engine is
    missing), or None to keep `rec`. The pick: a catalog text model with a GGUF build (`repo:Q4_K_M`)
    whose fit verdict here is `fits`, of the same family as AbstractCore's pick when one fits, else the
    largest that fits with native tool calling; largest = most parameters."""
    if not isinstance(rec, dict) or rec.get("route") not in TEXT_ROUTES or not _pick_engine_missing(rec):
        return None
    if llamacpp_installed is None:
        llamacpp_installed = _engine_installed(LLAMACPP_ENGINE)
    if not llamacpp_installed:
        return None
    if catalog is None:
        try:
            catalog = config_facade.model_catalog(None, engine=None, fits_only=False, hub=False, tags=None)
        except Exception:
            return None
    rows = catalog.get("rows") if isinstance(catalog, dict) else None
    pick_row_id = None
    for row in rows or []:
        for a in (row.get("artifacts") if isinstance(row, dict) else None) or []:
            if isinstance(a, dict) and a.get("artifact") in (rec.get("artifact"), rec.get("route_model")):
                pick_row_id = row.get("id")
    family = _family(pick_row_id or rec.get("route_model") or rec.get("artifact"))
    candidates = []
    for row in rows or []:
        if not isinstance(row, dict) or not (row.get("capabilities") or {}).get("text"):
            continue
        for a in row.get("artifacts") or []:
            art = str((a or {}).get("artifact") or "")
            fit = ((a or {}).get("fit") or {}).get("verdict")
            if (a or {}).get("provider") == GGUF_PROVIDER and art.endswith(GGUF_QUANT) and fit == "fits" and (a or {}).get("supported_on_host", True) is not False:
                candidates.append((row, a))
    if not candidates:
        return None

    def size(item: Any) -> float:
        return float(item[0].get("params_total") or 0)

    same = [c for c in candidates if family and _family(c[0].get("id")) == family]
    tools = [c for c in candidates if (c[0].get("capabilities") or {}).get("tools") == "native"]
    row, art = max(same or tools or candidates, key=size)
    presence = (art.get("presence") or {}).get("status")
    alt = {k: rec.get(k) for k in ("provider", "artifact", "route_provider", "route_model", "status", "engine_missing", "tier") if rec.get(k) is not None}
    out = dict(rec)
    out.pop("engine_missing", None)
    out.pop("tier", None)
    out.update({
        "provider": GGUF_PROVIDER,
        "artifact": art["artifact"],
        "route_provider": GGUF_PROVIDER,
        "route_model": art["artifact"],
        "status": "installed" if presence == "installed" else "absent",
        "download_bytes": art.get("download_bytes"),
        "display_name": row.get("display_name") or row.get("id"),
        "chosen_because": "llama.cpp is installed on this computer and this model fits it",
        "alternative": dict(alt, reason=f"{ENGINE_LABEL.get(str(alt.get('route_provider') or alt.get('provider')), alt.get('route_provider') or alt.get('provider'))} is not installed here"),
    })
    return out


def _apply_installed_text_engine_rule(recommended: Any) -> Any:
    """Swap the plan's text rows whose engine is missing (see `installed_text_engine_pick`) in every
    list of the recommended summary. One catalog read, one inventory read."""
    if not isinstance(recommended, dict):
        return recommended
    rows = recommended.get("recommended") if isinstance(recommended.get("recommended"), list) else []
    text = [r for r in rows if isinstance(r, dict) and r.get("route") in TEXT_ROUTES]
    if not text or not _engine_installed(LLAMACPP_ENGINE):
        return recommended
    text = [r for r in text if _pick_engine_missing(r)]
    if not text:
        return recommended
    try:
        catalog = config_facade.model_catalog(None, engine=None, fits_only=False, hub=False, tags=None)
    except Exception:
        return recommended
    swaps = {}
    for r in text:
        alt = installed_text_engine_pick(r, catalog=catalog, llamacpp_installed=True)
        if alt is not None:
            swaps[(r.get("route"), r.get("artifact"))] = alt
    if not swaps:
        return recommended
    out = dict(recommended)
    for key, value in recommended.items():
        if isinstance(value, list):
            out[key] = [swaps.get((v.get("route"), v.get("artifact")), v) if isinstance(v, dict) else v for v in value]
    return out


def _rule_may_apply(provider: Any) -> bool:
    """Cheap facts first (the engine inventory, no model listing): the provider's engine is reported
    NOT installed and llama.cpp is. Only then are the plan and the catalog read (they probe engines)."""
    engine = PROVIDER_ENGINE.get(str(provider or ""))
    return bool(engine) and _engine_installed(engine) is False and bool(_engine_installed(LLAMACPP_ENGINE))


def _text_pick_with_installed_engine() -> Optional[Dict[str, Any]]:
    """(AbstractCore's text row, the gateway's replacement) when the rule applies here, else None."""
    try:
        plan = config_facade.recommended_model_plan()
    except Exception:
        return None
    rows = plan.get("recommended") if isinstance(plan, dict) else None
    for r in rows or []:
        if isinstance(r, dict) and r.get("route") in TEXT_ROUTES:
            alt = installed_text_engine_pick(r)
            if alt is not None:
                return {"core": r, "pick": alt}
    return None


def correct_seeded_text_route(*, base_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Gateway boot: a FRESH-INSTALL seeded `input.text` that still names AbstractCore's pick whose
    engine is missing here is moved to the installed-engine pick (0958). Never touches a route the
    operator chose (it must equal the seeded pick exactly). Returns what changed, or None."""
    if core_server_base_url() or not _seed_marker():
        return None
    if not _rule_may_apply((capability_default_rows(base_dir=base_dir).get("input.text") or {}).get("provider")):
        return None
    found = _text_pick_with_installed_engine()
    if not found:
        return None
    core, pick = found["core"], found["pick"]
    rows = capability_default_rows(base_dir=base_dir)
    row = rows.get("input.text") or {}
    if str(row.get("provider") or "") != str(core.get("route_provider") or core.get("provider") or "") or str(row.get("model") or "") != str(core.get("route_model") or core.get("artifact") or ""):
        return None
    save_gateway_capability_default("input", "text", provider=pick["route_provider"], model=pick["route_model"], base_url="", base_dir=base_dir)
    return {"route": "input.text", "from": {"provider": row.get("provider"), "model": row.get("model")},
            "to": {"provider": pick["route_provider"], "model": pick["route_model"]}, "because": pick["chosen_because"]}


def gateway_model_availability_payload(*, base_dir: Optional[Path] = None) -> Dict[str, Any]:
    """The capability grid, annotated with local weight availability.

    Every route row gains `availability` (installed / absent / unknown /
    not_applicable, with the evidence that produced it) and, where the served
    model id is not the download reference, `download_artifact`. `recommended`
    carries the fresh-install set so a console can say "2 of 3 present", plus
    `gaps` -- the recommended models whose ROUTE is still empty, which is the
    only part of that set an operator is being asked to act on.

    READ-ONLY AND CHEAP BY CONTRACT: probes never download and never contact a
    model hub. They do talk to localhost daemons with short timeouts, so a
    caller runs this off the event loop.
    """

    payload = gateway_capability_defaults_payload(base_dir=base_dir)
    routes = payload.get("routes") if isinstance(payload, dict) else None
    rows = routes if isinstance(routes, list) else []
    out: Dict[str, Any] = {
        "ok": bool(payload.get("ok", True)) if isinstance(payload, dict) else True,
        "version": 1,
        "authority": payload.get("authority") if isinstance(payload, dict) else None,
        "source": payload.get("source") if isinstance(payload, dict) else None,
        "config_file": payload.get("config_file") if isinstance(payload, dict) else None,
        "routes": [],
        "recommended": {},
        "errors": list(payload.get("errors") or []) if isinstance(payload, dict) else [],
    }
    if isinstance(payload, dict) and payload.get("seeded"):
        out["seeded"] = payload["seeded"]
    # ONE PAYLOAD IS ONE SNAPSHOT. The rows and the recommended summary are two
    # calls that describe the same machine at the same moment; a sweep makes
    # them read each provider's library ONCE, so they cannot disagree and a
    # wedged `lms ls` costs its timeout once instead of once per probe.
    with config_facade.model_presence_sweep():
        try:
            out["routes"] = config_facade.annotate_model_availability(rows)
        except Exception as exc:
            # A failed probe must never take the grid down: the routes still
            # serve, the availability column simply has nothing to say.
            out["routes"] = [dict(row) for row in rows if isinstance(row, dict)]
            out["errors"].append(f"model availability probe failed: {exc}")
            out["ok"] = False
        try:
            out["recommended"] = _mark_recommended_route_gaps(
                config_facade.recommended_model_plan(), rows
            )
        except Exception as exc:
            out["errors"].append(f"recommended model probe failed: {exc}")
        else:
            try:
                out["recommended"] = _apply_installed_text_engine_rule(out["recommended"])
            except Exception as exc:  # the rule never takes the plan down
                out["errors"].append(f"installed-engine text pick failed: {exc}")
    return out


def model_not_downloaded(provider: str, model: str) -> Optional[Dict[str, Any]]:
    """The typed "download it first" answer for a model whose engine is here but whose weights are
    not, else None. Asked at SELECTION time only (operator ruling 2026-10-29: a voice can be
    selected if and only if its model is downloaded; synthesis never checks). Generic: AbstractCore's availability probe for
    the (provider, model) pair, never an engine's message text; the size comes from the
    catalog when it knows the artifact. Read-only, no download, no hub call for the probe."""
    pid, mid = str(provider or "").strip(), str(model or "").strip()
    if not pid or not mid:
        return None
    try:
        with config_facade.model_presence_sweep():
            rows = config_facade.annotate_model_availability([{"provider": pid, "model": mid}])
    except Exception:  # noqa: BLE001 - unknown is not "absent": the call goes ahead as before
        return None
    availability = (rows[0] or {}).get("availability") if rows else None
    if not isinstance(availability, dict) or availability.get("status") != "absent" or availability.get("downloadable") is False:
        return None
    artifact = str(availability.get("artifact") or rows[0].get("download_artifact") or mid)
    size_bytes: Optional[int] = None
    try:
        payload = config_facade.model_catalog(artifact)
        for row in payload.get("rows") or []:
            for art in row.get("artifacts") or []:
                if art.get("provider") == pid and str(art.get("artifact")) == artifact and isinstance(art.get("download_bytes"), int):
                    size_bytes = int(art["download_bytes"])
    except Exception:  # noqa: BLE001 - the size is advice; the answer stands without it
        size_bytes = None
    size_mb = round(size_bytes / 1_000_000) if size_bytes else None
    command = f"{GATEWAY_CLI} models download {pid} {artifact}"
    size_text = f" ({size_mb} MB)" if size_mb else ""
    return {
        "reason_code": "model_not_downloaded",
        "message": f"The voice model {artifact}{size_text} is not downloaded on this computer yet, so it cannot be the default voice. Download it first (Models page, or: {command})",
        "provider": pid,
        "model": mid,
        "artifact": artifact,
        "size_mb": size_mb,
        "command": command,
        "download": {"method": "POST", "path": "/api/gateway/models/download", "body": {"provider": pid, "artifact": artifact}},
    }


def recommended_core_model_downloads() -> list[Dict[str, str]]:
    """`{route, provider, artifact}` for the recommended fresh-install set."""

    try:
        return list(config_facade.recommended_model_downloads())
    except Exception:
        return []


def core_model_download(
    provider: str,
    artifact: str,
    *,
    progress_cb: Any = None,
    base_url: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Run AbstractCore's materializer for ONE artifact. Blocking, explicit.

    Never called on a request path: the Gateway's job runner
    (`model_downloads.py`) owns the thread, the single-flight and the progress
    buffer; this is only the door the work goes through.
    """

    return config_facade.download_model_artifact(
        provider,
        artifact,
        progress_cb=progress_cb,
        base_url=base_url,
        dry_run=dry_run,
    )


# ---------------------------------------------------------------------------
# Models & engines -- AbstractCore's model browser and engine installer, inherited
# ---------------------------------------------------------------------------
#
# ONE IMPLEMENTATION, TWO ENTRY POINTS. AbstractCore (>= 2.14.0) owns the host
# profile, local-engine detection and installs, the model catalog and its fit
# verdicts, the installed-model listing, deletes, and the host job registry.
# The Gateway re-exposes those payloads UNCHANGED (routes, CLI, console tabs)
# through this door and adds only what is Gateway-proper: who may act (admin
# rows, `allow_engine_install`), the audit trail, and the CLI spelling on job
# cards. There is no `shutil.which` / subprocess / engine logic here or in any
# other Gateway module -- a second opinion is exactly the drift this seam
# prevents.
#
# ERRORS ARE TYPED BY THE RUNTIME FACADE, NOT BY ABSTRACTCORE: `CoreTooOld`
# (installed AbstractCore predates these modules -> 501), `RuntimeError`
# (AbstractCore missing -> 503) and `HostActionRefused` (a refusal with its HTTP
# status and body). Routes import them from here.

CoreTooOld = config_facade.AbstractCoreTooOld
HostActionRefused = config_facade.HostActionRefused


class RuntimeTooOld(NotImplementedError):
    """The installed AbstractRuntime's facade predates a seam argument the gateway was asked to
    pass (-> 501 `abstractruntime_too_old`, in words). Never a silent fallback to the old answer."""

    def __init__(self, feature: str, *, missing: str):
        self.feature = str(feature)
        self.missing = str(missing)
        super().__init__(
            f"{self.feature} needs a newer AbstractRuntime on this gateway (its facade has no {self.missing}). "
            "Upgrade it with: pip install -U abstractruntime"
        )


def _accepts_kwargs(fn: Any, names: Any) -> bool:
    import inspect

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True  # not introspectable: let the call itself answer
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return True
    return all(n in params for n in names)

#: The CLI that job cards and `cli_equivalent` name on this entry point.
GATEWAY_CLI = "abstractgateway"
_CORE_CLI_PREFIX = "abstractcore "


def gateway_cli_equivalent(job: Any) -> Any:
    """Rewrite a Core job's `cli_equivalent` to the `abstractgateway …` twin.

    AbstractCore composes `abstractcore models download ollama qwen3:8b`; the
    Gateway CLI takes the same verbs and arguments (`abstractgateway models
    download ollama qwen3:8b`), so the rewrite is the program name only. Jobs
    started elsewhere on the host (a core CLI job read back from its persisted
    snapshot) are rewritten too: the Gateway twin does the same thing here.
    """

    if not isinstance(job, dict):
        return job
    out = dict(job)
    cli = out.get("cli_equivalent")
    if isinstance(cli, str) and cli.startswith(_CORE_CLI_PREFIX):
        out["cli_equivalent"] = GATEWAY_CLI + " " + cli[len(_CORE_CLI_PREFIX):]
    return out


def core_models_engines_support() -> Dict[str, Any]:
    """`{available, abstractcore_version, required, missing}`; never raises."""

    try:
        return dict(config_facade.models_engines_support())
    except Exception as exc:  # an older Runtime facade without the probe
        return {"available": False, "abstractcore_version": None, "required": "2.14.0", "missing": [str(exc)]}


def core_host_profile(*, refresh: bool = False) -> Dict[str, Any]:
    """Contract A (`host_profile_v1`)."""

    return config_facade.host_profile(refresh=refresh)


def core_engine_inventory(*, probe: bool = False) -> Dict[str, Any]:
    """Contract B (`engines_status_v1`)."""

    return config_facade.engine_inventory(probe=probe)


def core_engine_status(engine_id: str, *, probe: bool = False) -> Dict[str, Any]:
    """One contract-B row (404 `HostActionRefused` for an unknown id)."""

    return config_facade.engine_status(engine_id, probe=probe)


def core_engine_install_plan(engine_id: str) -> Dict[str, Any]:
    return config_facade.engine_install_plan(engine_id)


def core_engine_download_url(engine_id: str) -> str:
    return config_facade.engine_download_url(engine_id)


def core_engine_install(
    engine_id: str,
    *,
    dry_run: bool = False,
    force: bool = False,
    allow: bool,
    run_inline: Optional[bool] = None,
) -> Dict[str, Any]:
    """Start an engine install job. `allow` is the Gateway's `allow_engine_install`."""

    job = config_facade.engine_install(engine_id, dry_run=dry_run, force=force, allow=allow, run_inline=run_inline)
    return gateway_cli_equivalent(job)


def core_model_catalog(
    q: Optional[str] = None,
    *,
    engine: Optional[str] = None,
    fits_only: bool = False,
    hub: bool = False,
    tags: Optional[list] = None,
    **paging: Any,
) -> Dict[str, Any]:
    """Contract C (`model_catalog_v1`). `paging`: `hub_page` / `hub_page_size`, passed only when
    asked (the facade refuses them in words on an AbstractCore without Hugging Face pages)."""

    if paging and not _accepts_kwargs(config_facade.model_catalog, paging):
        if "detail_repo" in paging and not _accepts_kwargs(config_facade.model_catalog, ["detail_repo"]):
            raise RuntimeTooOld("Selected Hugging Face repository details", missing="model_catalog(detail_repo=)")
        if "extended" in paging and not _accepts_kwargs(config_facade.model_catalog, ["extended"]):
            raise RuntimeTooOld("Every quant of a model", missing="model_catalog(extended=)")
        raise RuntimeTooOld("Hugging Face search pages", missing="model_catalog(hub_page=, hub_page_size=)")
    return config_facade.model_catalog(q, engine=engine, fits_only=fits_only, hub=hub, tags=tags, **paging)


def core_installed_models(provider: Optional[str] = None) -> Dict[str, Any]:
    """Contract D (`models_installed_v1`)."""

    return config_facade.list_installed_models(provider)


def core_model_delete(
    provider: str,
    artifact: str,
    *,
    dry_run: bool = False,
    force: bool = False,
    run_inline: Optional[bool] = None,
) -> Dict[str, Any]:
    """Start a delete job; blockers are checked first (409 / 404 `HostActionRefused`)."""

    job = config_facade.delete_model_artifact(provider, artifact, dry_run=dry_run, force=force, run_inline=run_inline)
    return gateway_cli_equivalent(job)


def core_start_model_download(
    provider: str,
    artifact: str,
    *,
    dry_run: bool = False,
    expected_bytes: Optional[int] = None,
    run_inline: Optional[bool] = None,
) -> Dict[str, Any]:
    """Start (or join) a download job in AbstractCore's host job registry."""

    job = config_facade.start_model_download_job(
        provider, artifact, dry_run=dry_run, expected_bytes=expected_bytes, run_inline=run_inline
    )
    return gateway_cli_equivalent(job)


def core_host_jobs(*, kind: Optional[str] = None, status: Optional[str] = None) -> Dict[str, Any]:
    """`host_jobs_v1`: every host job, newest first (this process and persisted ones)."""

    payload = dict(config_facade.host_jobs_list(kind=kind, status=status))
    payload["jobs"] = [gateway_cli_equivalent(job) for job in (payload.get("jobs") or [])]
    return payload


def core_host_job(job_id: str) -> Optional[Dict[str, Any]]:
    job = config_facade.host_job(job_id)
    return gateway_cli_equivalent(job) if job is not None else None


def core_host_job_cancel(job_id: str, *, by: str = "api", user: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Cancel a host job, saying who asked (`api`, or `console` for a click in a console)."""

    job = config_facade.host_job_cancel(job_id, by=by, user=user)
    return gateway_cli_equivalent(job) if job is not None else None


def core_console_fragment(kind: str) -> Dict[str, str]:
    """AbstractCore's embeddable console screen (`models` | `engines`): `{html, js, css}`."""

    return config_facade.console_fragment(kind)


# ---------------------------------------------------------------------------
# Provider endpoint profiles -- provider config, therefore Core-owned
# ---------------------------------------------------------------------------
#
# THE RULING (2026-08-01): a profile the operator creates from EITHER console is
# provider configuration, so it lands in Core's `provider_profiles`. The Gateway
# keeps the hosting columns (`scope`, `capabilities`) on the same Core row
# instead of a second file, and per-USER overlays remain the one place a
# Gateway-only profile can live. `provider_endpoint_profiles.py` is the Gateway
# layer over these three functions.


def list_core_provider_profiles() -> list[Dict[str, Any]]:
    """Every profile in the Core store, with secrets, or `[]`.

    Never raises: a store the Gateway cannot read must degrade to "no profiles
    configured", exactly as an absent file did.
    """

    try:
        rows = config_facade.list_provider_profiles()
    except Exception:
        return []
    return [dict(row) for row in rows if isinstance(row, dict)]


def save_core_provider_profile(profile_id: str, **fields: Any) -> Dict[str, Any]:
    """Create or update a profile in the Core store. Raises on a rejected value."""

    return dict(config_facade.set_provider_profile(profile_id, **fields))


def delete_core_provider_profile(profile_id: str) -> bool:
    """Delete a profile from the Core store."""

    try:
        return bool(config_facade.delete_provider_profile(profile_id))
    except Exception:
        return False


def core_config_file(*, config_file: Optional[Path] = None, apply_env: bool = True) -> str:
    """The AbstractCore config file path a read or write would resolve to."""

    if config_file is not None:
        return config_facade.capability_default_config_file(config_file=config_file, apply_env=apply_env)
    return config_facade.capability_default_config_file(apply_env=apply_env)


def read_core_config_api_key(config_file: Any, attr: str) -> str:
    """A provider API key held in an AbstractCore config file.

    Never applies environment side effects and returns `""` rather than raising
    when the file or attribute is absent.
    """

    return config_facade.read_config_api_key(config_file, attr)


def core_email_settings() -> Dict[str, Any]:
    """AbstractCore's stored mail connection, or `{}`.

    AbstractCore holds the host's IMAP/SMTP settings in its `email` config
    section and its own mail tools resolve from it. Gateway features that reach
    the same mailbox read it here rather than requiring the operator to state
    the same host twice, once per entry point. Passwords never travel: the
    section names the environment variable a password is read from.

    Never raises; an unreadable or absent config reads as `{}`.
    """

    try:
        settings = config_facade.read_email_settings()
    except Exception:
        return {}
    return dict(settings) if isinstance(settings, dict) else {}


def core_maintenance_settings() -> Dict[str, Any]:
    """AbstractCore's stored maintenance-triage LLM settings, or `{}`.

    AbstractCore holds the triage assistant's provider settings in its
    `maintenance` config section. The Gateway runs the same assistant, so it
    reads that store rather than asking the operator to state the model, base
    URL and limits a second time under Gateway environment names.

    Never raises; an unreadable or absent config reads as `{}`.
    """

    try:
        settings = config_facade.read_maintenance_settings()
    except Exception:
        return {}
    return dict(settings) if isinstance(settings, dict) else {}


def _row_key(row: Dict[str, Any]) -> str:
    """A route row's key, rebuilt from kind/modality when the row omits it."""

    key = str(row.get("key") or "").strip().lower()
    if key:
        return key
    kind = str(row.get("kind") or row.get("direction") or "").strip().lower()
    modality = str(row.get("modality") or "").strip().lower()
    if not kind or not modality:
        return ""
    # `task` on a spec row is descriptive ("text_generation"), not a route
    # segment; the 3-part image/video/scene3d routes ship an explicit `key`.
    return f"{kind}.{modality}"


def _clean_lower(value: Any) -> Optional[str]:
    text = str(value or "").strip().lower()
    return text or None


def _unreadable_store_errors(config_file: Any) -> list[str]:
    """`[]`, or one loud line when the store exists and does not parse.

    A CORRUPT STORE MUST NOT LOOK LIKE A FRESH INSTALL. AbstractCore already
    refuses to destroy an unparseable config -- it backs the file up and falls
    back to defaults for the session (`manager._load_config`) -- but that
    fallback reaches this payload as every route `not_configured`, which is
    byte-for-byte what a brand-new install looks like. The operator would then
    be told to configure a default they configured months ago, and the next
    save would write defaults over the (recoverable) file.

    So the control plane says it. Best-effort and never raises: a payload that
    could not run its own diagnostic still serves the routes.
    """
    if not config_file:
        return []
    try:
        path = Path(str(config_file)).expanduser()
        if not path.is_file():
            return []
        json.loads(path.read_text(encoding="utf-8"))
        return []
    except FileNotFoundError:
        return []
    except json.JSONDecodeError as exc:
        backups = []
        try:
            backups = sorted(p.name for p in path.parent.glob(path.name + ".corrupt-*.bak"))
        except Exception:
            backups = []
        recovery = f" A copy was preserved as {backups[-1]}." if backups else ""
        return [
            f"The AbstractCore config store at {path} could not be parsed ({exc}); "
            "capability defaults below are DEFAULTS, not what you configured."
            f"{recovery} Fix or restore the file before saving - a save overwrites it."
        ]
    except Exception:
        return []


def _seed_marker(**kwargs: Any) -> Optional[str]:
    """The seed version (`"recommended-v2"` since AbstractCore 2.19.2) when this
    store's routes came from the fresh-install seed, else ``None``. Provenance only -- see
    `config_facade.capability_defaults_seed_marker`. Surfaced on the payload so
    a console can label the seeded rows "recommended" instead of letting
    them read as values the operator chose."""
    try:
        return config_facade.capability_defaults_seed_marker(**kwargs)
    except Exception:
        return None


def _local_core_payload() -> Dict[str, Any]:
    config_file = config_facade.capability_default_config_file()
    payload = {
        "ok": True,
        "version": 1,
        "authority": "abstractcore.local",
        "writable": True,
        "source": "abstractcore.local",
        "config_file": config_file,
        "routes": config_facade.list_capability_defaults(),
        "errors": _unreadable_store_errors(config_file),
    }
    seeded = _seed_marker()
    if seeded:
        payload["seeded"] = seeded
    return payload


def set_model_context(provider: str, model: str, context_length: Optional[int], *, config_file: Optional[Path]) -> Any:
    """Set (or clear) the context a local model is loaded with, through AbstractRuntime's config
    facade (gateway ADR 0001: no AbstractCore import here). An older Runtime -> RuntimeTooOld; an
    older Core -> CoreTooOld; both in words (501), never a silent no-op."""
    fn = getattr(config_facade, "set_model_context", None)
    if fn is None:
        raise RuntimeTooOld("Setting a model's context", missing="config_facade.set_model_context")
    return fn(provider, model, context_length, config_file=config_file)


def runtime_core_config_file(base_dir: Optional[Path]) -> Optional[Path]:
    """The AbstractCore config file a RUNTIME built for this scope should read.

    The per-user overlay when this scope has one, otherwise THE Core store.
    Handing a runtime `<data_dir>/config/abstractcore.json` is how the second
    store reached the execution path: a run then resolved its provider from a
    file the `abstractcore` CLI never opens.
    """

    return _scoped_core_config_path(base_dir) or _core_store_path()


def core_store_path() -> Optional[Path]:
    """THE Core store path, for a caller that needs the FILE (a migration).

    Public because the retirement of the second store has to name both paths;
    everything else in the Gateway should ask this module for values, not for
    the file they live in.
    """

    return _core_store_path()


def default_core_config_document() -> Dict[str, Any]:
    """AbstractCore's untouched config document -- the baseline of a store merge."""

    return dict(config_facade.default_config_document())


def merge_core_config_documents(
    baseline: Optional[Dict[str, Any]],
    mine: Dict[str, Any],
    disk: Dict[str, Any],
) -> Dict[str, Any]:
    """AbstractCore's OWN three-way store merge. The Gateway restates no rules."""

    return dict(config_facade.merge_config_documents(baseline, mine, disk))


def _core_store_path() -> Optional[Path]:
    """THE Core store, resolved by AbstractCore's own resolver. Never re-derived.

    A second resolution -- even one that "looks the same" -- is how the two
    entry points came to serve two files. `capability_default_config_path`
    forwards to `abstractcore.config.manager.resolve_config_file`, so
    `ABSTRACTCORE_CONFIG_FILE` / `ABSTRACTCORE_CONFIG_DIR` and the default
    `~/.abstractcore/config/abstractcore.json` mean here exactly what they mean
    to `abstractcore config defaults`.
    """

    try:
        return Path(str(config_facade.capability_default_config_path())).expanduser()
    except Exception:
        return None


def _scoped_core_config_path(base_dir: Optional[Path]) -> Optional[Path]:
    """The per-USER overlay for this scope, or ``None`` for "the Core store".

    An overlay exists only for a per-user runtime under a user-auth Gateway.
    The gateway ROOT is deliberately not a scope: an admin editing a default
    edits the source, which is the whole of the operator's ruling. `None` here
    is what routes a read or a write to the Core store.
    """

    if base_dir is None:
        return None
    try:
        from .users import gateway_data_dir_from_env, gateway_user_auth_enabled

        if not gateway_user_auth_enabled():
            return None
        if _same_path(Path(base_dir), gateway_data_dir_from_env()):
            return None
        return _core_config_path_for_base_dir(base_dir)
    except Exception:
        return None


def _writable_scoped_core_config_path(base_dir: Optional[Path]) -> Optional[Path]:
    return _scoped_core_config_path(base_dir)


def _core_config_path_for_base_dir(base_dir: Path) -> Path:
    try:
        return Path(base_dir).expanduser().resolve() / "config" / "abstractcore.json"
    except Exception:
        return Path(base_dir) / "config" / "abstractcore.json"


def _save_core_config_route(
    path: Path,
    kind: str,
    modality: str,
    *,
    task: Optional[str] = None,
    provider: Optional[str],
    model: Optional[str],
    base_url: Optional[str],
    reasoning: Optional[str] = None,
    options: Dict[str, Any],
) -> None:
    if not config_facade.set_capability_default(
        kind,
        modality,
        task=task,
        provider=provider,
        model=model,
        base_url=base_url,
        reasoning=reasoning,
        options=options,
        config_file=path,
        apply_env=False,
    ):
        # Belt and braces. AbstractCore raises `CapabilityDefaultWriteError`
        # (a ValueError, so the PUT route's handler turns it into a 400 with
        # the reason attached) rather than returning a reason-free False. This
        # branch stays for a store implementation that only says "no".
        suffix = f".{task}" if _clean(task) else ""
        raise ValueError(f"Failed to set capability default {kind}.{modality}{suffix}")


def _clear_core_config_route(path: Path, kind: str, modality: str, *, task: Optional[str] = None) -> None:
    if not config_facade.clear_capability_default(kind, modality, task=task, config_file=path, apply_env=False):
        suffix = f".{task}" if _clean(task) else ""
        raise ValueError(f"Failed to clear capability default {kind}.{modality}{suffix}")


def _same_path(a: Optional[Path], b: Optional[Path]) -> bool:
    if a is None or b is None:
        return False
    try:
        return a.expanduser().resolve() == b.expanduser().resolve()
    except Exception:
        return str(a) == str(b)


def _load_configured_routes_from_core_config(path: Path) -> Dict[str, Dict[str, Any]]:
    """The routes ONE SCOPE overrides with. An absent scope file overrides with nothing.

    THE SEED IS PER INSTALL, NOT PER SCOPE. AbstractCore seeds its recommended
    capability routes when a config file has never existed there (operator
    ruling 2026-08-01) so a fresh install works out of the box. This function
    is not an install read: it is the OVERLAY read that answers "does this
    scope -- this principal, this gateway runtime -- override the store below
    it?", and there the only honest answer for a file that does not exist is
    "no". Seeding here would make every newly created user silently shadow the
    operator's gateway-wide default with the framework recommendation, and the
    admin would have no way to set a default that new users inherit. The
    install-level read (`_local_core_payload`) still
    gets the seed, so a fresh gateway still works out of the box and its users
    still inherit the recommendation through the normal inheritance path.
    """
    try:
        if not Path(path).expanduser().exists():
            return {}
    except Exception:
        return {}
    try:
        routes: Dict[str, Dict[str, Any]] = {}
        for row in config_facade.list_capability_defaults(config_file=path, apply_env=False):
            if not isinstance(row, dict):
                continue
            key = str(row.get("key") or "").strip()
            if key and bool(row.get("configured")):
                routes[key] = dict(row)
        return routes
    except Exception:
        return {}


def _apply_core_config_routes(payload: Dict[str, Any], *, config_path: Path, source: str) -> tuple[Dict[str, Any], bool]:
    configured_routes = _load_configured_routes_from_core_config(config_path)
    if not configured_routes:
        return payload, False

    try:
        specs = config_facade.capability_default_specs()
    except Exception:
        specs = {}

    existing_rows = payload.get("routes") if isinstance(payload.get("routes"), list) else []
    rows_by_key: Dict[str, Dict[str, Any]] = {}
    for row in existing_rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "").strip()
        if key:
            rows_by_key[key] = dict(row)
    for key, route in configured_routes.items():
        row = dict(specs.get(key, {"key": key}))
        row.update(route)
        row["key"] = key
        parts = [part for part in key.split(".") if part]
        if len(parts) >= 2:
            row.setdefault("kind", parts[0])
            row.setdefault("modality", parts[1])
            if len(parts) >= 3:
                row.setdefault("task", parts[2])
        row["configured"] = True
        row["source"] = source
        rows_by_key[key] = row

    payload = dict(payload)
    payload["routes"] = [rows_by_key[key] for key in sorted(rows_by_key)]
    return payload, bool(configured_routes)


def _apply_scoped_core_defaults(payload: Dict[str, Any], *, base_dir: Optional[Path]) -> Dict[str, Any]:
    """Layer THIS USER's overlay over the one Core base. One layer, not two."""

    principal_path = _scoped_core_config_path(base_dir)
    if principal_path is None:
        return payload

    payload = dict(payload)
    payload.setdefault("principal_config_file", str(principal_path))
    payload, principal_applied = _apply_core_config_routes(
        payload,
        config_path=principal_path,
        source="abstractcore.runtime",
    )
    payload["principal_defaults"] = bool(principal_applied)
    payload["ok"] = bool(payload.get("ok", True))
    payload["writable"] = True
    if principal_applied:
        payload["authority"] = "abstractcore.runtime"
        payload["source"] = "abstractcore.runtime"
    return payload


def _core_server_json(method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    base = core_server_base_url()
    if not base:
        raise RuntimeError("ABSTRACTCORE_SERVER_BASE_URL is not configured")
    url = core_server_url(base, path)
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    token = core_server_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(request, timeout=8.0) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"AbstractCore config route returned HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise RuntimeError(f"AbstractCore config route unavailable: {exc}") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise RuntimeError("AbstractCore config route returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("AbstractCore config route returned a non-object payload")
    return payload


def voice_input_route_hint(provider: str, model: Optional[str]) -> Optional[Dict[str, Any]]:
    """AbstractCore's served hint for the gateway's configured speech-input route (round 16).

    Through the Runtime facade (`config_facade.voice_input_hint`, AbstractCore >= 2.26.0),
    never AbstractCore directly: `{"sentence", "code", ...}` or None. Clients show
    `sentence` verbatim next to the engine line; nothing is computed client-side.
    """
    return config_facade.voice_input_hint({"provider": provider, "model": model})


def core_server_base_url() -> str:
    raw = os.getenv("ABSTRACTCORE_SERVER_BASE_URL")
    return raw.strip().rstrip("/") if isinstance(raw, str) and raw.strip() else ""


def core_server_token() -> str:
    for name in (
        "ABSTRACTGATEWAY_ABSTRACTCORE_SERVER_AUTH_TOKEN",
        "ABSTRACTGATEWAY_ABSTRACTCORE_SERVER_API_KEY",
        "ABSTRACTCORE_AUTH_TOKEN",
        "ABSTRACTCORE_SERVER_API_KEY",
    ):
        raw = os.getenv(name)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return ""


def core_server_url(base: str, path: str) -> str:
    base = base.rstrip("/")
    clean_path = "/" + path.lstrip("/")
    if urllib.parse.urlsplit(base).path.rstrip("/").endswith("/v1"):
        return f"{base}{clean_path}"
    return f"{base}/v1{clean_path}"


def _core_server_base_url() -> str:
    return core_server_base_url()


def _core_server_token() -> str:
    return core_server_token()


def _core_server_url(base: str, path: str) -> str:
    return core_server_url(base, path)


def _split_route(value: str) -> tuple[str, str]:
    raw = str(value or "").strip()
    if "." in raw:
        left, right = raw.split(".", 1)
        return left, right
    if ":" in raw:
        left, right = raw.split(":", 1)
        return left, right
    raise ValueError("Capability route must be written as kind.modality, for example output.text.")


def _clean(value: Any) -> Optional[str]:
    return value.strip() if isinstance(value, str) and value.strip() else None
