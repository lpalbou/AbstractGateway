"""Automation workspaces resolved at EACH run (round 13, R13-W2 follow-up + adversary F1).

Occurrences are started by AbstractRuntime from inputs frozen at admission, never through a gateway
door, so the gateway resolves them through the runtime's host hook
``Runtime.set_occurrence_input_resolver`` (wired per plane by the bundle host): at every occurrence's
admission (its run start) EVERY automation's workspaces are guarded again against the policy as it
is NOW (``run_workspace_guard.guard_run_vars``: session > account > gateway, the eligible set and
caps, the built-in denies). The runtime freezes the answer with the occurrence's inputs, so a
replayed dispatch is byte-identical. The keys the gateway derived when the definition was SAVED are
never trusted: they are stripped first, and only the authoritative choice is kept:

- "Use my default" — ``target.input_data.workspace = {"configured": false}`` (never a snapshot of
  the default): the owner's default as it is now; a wider default applies from the next run.
- An explicit choice — ``workspace: {posture, default_mode, folders}``: re-clamped to the CURRENT
  eligible set and caps; a row the admin refused since is dropped, a cap lowered since lowers the
  row, each recorded with the gateway's sentence under ``_gateway_workspace.clamped``.
- A pre-round-11 definition with only a client ``workspace_allowed_paths`` list: the list still
  only narrows (entries the policy no longer reaches are dropped).

A definition saved before this rule that followed the default (no payload, gateway-derived keys at
the account/gateway level) is recognised as following. The save side (routes/automations.py
`_guarded_input_data`) uses `follows_default` and `strip_derived` so an echoed old snapshot in a
revision is ignored.
"""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

from .automation_defaults import UNTRUSTED_INPUT_KEY

logger = logging.getLogger("abstractgateway.automations")

#: The stored marker: follow the owner's default at each run.
FOLLOW_DEFAULT: Dict[str, Any] = {"configured": False}

#: Keys the gateway derives from the effective workspaces when it guards a run's inputs. With
#: ``configured: false`` none of them is ever taken from a stored definition or a client.
DERIVED_KEYS = (
    "workspace_access_mode",
    "workspace_allowed_paths",
    "workspace_read_only_paths",
    "workspace_writable_paths",
    "workspace_ignored_paths",
    "workspace_builtin_deny_prefixes",
    "workspace_builtin_allow",
    "_gateway_workspace",
    "workspaceAccessMode",
    "workspaceAllowedPaths",
    "workspaceIgnoredPaths",
)

#: `_gateway_workspace.level` values meaning "the gateway resolved the owner's default here".
_DEFAULT_LEVELS = ("account", "gateway")


def follows_default(input_data: Mapping[str, Any]) -> bool:
    """Does this automation input follow its owner's default workspaces?

    Yes for ``workspace: {"configured": false}``, and for a pre-rule definition with no workspace
    payload whose derived keys the gateway wrote at the account/gateway level."""
    workspace = input_data.get("workspace")
    if isinstance(workspace, Mapping):
        return workspace.get("configured") is False
    if workspace is not None:
        return False
    record = input_data.get("_gateway_workspace")
    return isinstance(record, Mapping) and record.get("level") in _DEFAULT_LEVELS


def strip_derived(data: Dict[str, Any]) -> Dict[str, Any]:
    """Drop every gateway-derived workspace key (and the payload): the guard derives them again."""
    for key in DERIVED_KEYS:
        data.pop(key, None)
    data.pop("workspace", None)
    runtime_ns = data.get("_runtime")
    if isinstance(runtime_ns, dict):
        from abstractruntime.utils.workspace_paths import WRITABLE_PATHS_KEY

        runtime_ns.pop(WRITABLE_PATHS_KEY, None)
    return data


def resolve_occurrence_input(
    input_data: Mapping[str, Any],
    *,
    data_dir: Any,
    root_data_dir: Any,
    tenant_id: str,
    user_id: str,
    session_id: str,
) -> Dict[str, Any]:
    """One automation occurrence's input with its workspaces guarded against the policy NOW."""
    from .client_media import refuse_client_media_paths
    from .run_workspace_guard import guard_run_vars

    # A definition stored before media had to be uploaded attachments fails its occurrence here, with the sentence,
    # instead of having the model read a path of the gateway's machine (client_media.py).
    refuse_client_media_paths(input_data)
    data = copy.deepcopy(dict(input_data))
    following = follows_default(data)
    chosen = data.get("workspace") if not following and isinstance(data.get("workspace"), Mapping) else None
    legacy: Dict[str, Any] = {}
    if not following and chosen is None:
        # A pre-round-11 client list (no payload, not gateway-derived): it still only narrows.
        for key in ("workspace_allowed_paths", "workspace_access_mode"):
            if key in data:
                legacy[key] = data[key]
    strip_derived(data)
    data.update(legacy)
    if chosen is not None:
        data["workspace"] = copy.deepcopy(dict(chosen))  # the one-off level: clamped by the guard
    guard_run_vars(
        data,
        data_dir=Path(str(data_dir)),
        root_data_dir=Path(str(root_data_dir)),
        session_id=session_id,
        tenant_id=tenant_id,
        user_id=user_id,
    )
    if following:
        data["workspace"] = dict(FOLLOW_DEFAULT)
    elif chosen is not None:
        data["workspace"] = copy.deepcopy(dict(chosen))  # kept as chosen; what applied is recorded
    return data


def make_occurrence_input_resolver(
    *, data_dir: Any, root_data_dir: Any, tenant_id: str, user_id: str
) -> Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]:
    """The runtime hook for ONE plane (one runtime = one owner): every occurrence's workspaces
    are guarded against the policy as it is at its admission."""

    def resolve(definition: Dict[str, Any], input_data: Dict[str, Any]) -> Dict[str, Any]:
        return resolve_occurrence_input(
            input_data,
            data_dir=data_dir,
            root_data_dir=root_data_dir,
            tenant_id=tenant_id,
            user_id=user_id,
            session_id=str(definition.get("session_id") or ""),
        )

    return resolve


#: The `_runtime` keys an extension resolver may change (contract gateway-seam.md section 4): the seat and the
#: seat's model settings, each set or removed, and the FIFTH key, the untrusted-input mark, set to `true` only
#: (`_check_untrusted_mark`). Nothing about tools, workspaces or origin, and nothing about trust but that mark.
EXTENSION_RUNTIME_KEYS = ("agora_agent", "provider", "model", "thinking", UNTRUSTED_INPUT_KEY)
#: The fifth key's own rule (abstractoffice web-reading.md section 4, ask 1): an office whose room has read the web
#: marks every later turn of its seats `_runtime.untrusted_input: true`, and the runtime builds that run's untrusted
#: tool policy from the mark it reads in the resolver's answer (AbstractRuntime automations/controller.py, 'The host
#: may MARK this occurrence as reading text written by other people'; read ON only). The runtime's own rule holds
#: here: an extension may set the mark to `true`, never to any other value, and never clear or change a mark its
#: input carried (the trigger's, the definition's, a stored target's).
_ABSENT = object()


class OccurrenceResolverError(RuntimeError):
    """An extension resolver changed what it may not; fails that occurrence's admission (no run starts)."""

    reason_code = "occurrence_resolver_overreach"


def _runtime_entry(data: Mapping[str, Any], key: str) -> Any:
    runtime_ns = data.get("_runtime")
    return runtime_ns.get(key, _ABSENT) if isinstance(runtime_ns, dict) else _ABSENT


def _check_untrusted_mark(before: Mapping[str, Any], after: Mapping[str, Any], *, name: str) -> None:
    """The fifth key may only be SET TO TRUE: unchanged passes (whatever the input carried), set to `true` passes,
    anything else (another value, or a mark cleared) is the extension's overreach."""
    was, now = _runtime_entry(before, UNTRUSTED_INPUT_KEY), _runtime_entry(after, UNTRUSTED_INPUT_KEY)
    if was is now or (type(was) is type(now) and was == now) or now is True:
        return
    what = f"cleared _runtime.{UNTRUSTED_INPUT_KEY}" if now is _ABSENT else f"set _runtime.{UNTRUSTED_INPUT_KEY} to {now!r}"
    raise OccurrenceResolverError(
        f"{OccurrenceResolverError.reason_code}: the {name} occurrence resolver {what}; the untrusted-input mark may "
        "only be set to true, never cleared or changed once set"
    )


def _without_extension_keys(data: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(dict(data))
    runtime_ns = out.get("_runtime")
    if isinstance(runtime_ns, dict):
        for key in EXTENSION_RUNTIME_KEYS:
            runtime_ns.pop(key, None)
        if not runtime_ns:
            out.pop("_runtime")
    return out


def _changed_paths(before: Any, after: Any, prefix: str = "") -> list:
    if isinstance(before, dict) and isinstance(after, dict):
        out: list = []
        for key in sorted(set(before) | set(after), key=str):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key in before and key in after:
                out.extend(_changed_paths(before[key], after[key], path))
            elif isinstance(before.get(key, after.get(key)), dict):
                # A whole object added or removed: name its leaves (`_runtime.tool_policy`, not `_runtime`).
                out.extend(_changed_paths(before.get(key, {}), after.get(key, {}), path) or [path])
            else:
                out.append(path)
        return out
    return [] if before == after else [prefix or "(input)"]


def _plain(value: Any, *, name: str) -> Any:
    """A plain JSON copy (dicts, lists, strings, numbers, booleans, null): nothing an extension returns can carry
    behaviour (a subclass's `__eq__`, a kept reference) past the check."""
    import json

    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError) as e:
        raise OccurrenceResolverError(
            f"{OccurrenceResolverError.reason_code}: the {name} occurrence resolver returned a value that is not plain JSON ({e})"
        ) from None


def _is_prefixed_seat(seat: Any, prefix: str) -> bool:
    rest = seat[len(prefix):] if isinstance(seat, str) and seat.startswith(prefix) else ""
    return bool(rest) and ":" not in rest and rest == rest.strip()


def check_extension_answer(before: Mapping[str, Any], after: Any, *, name: str, seat_prefix: Optional[str] = None) -> Dict[str, Any]:
    """The four-key rule, and the fifth key's: compared with its input, an extension's answer may differ only in
    `_runtime.{agora_agent, provider, model, thinking}` (each set or removed) and `_runtime.untrusted_input` (set to
    `true` only, never cleared or changed); a seat it writes must start with `seat_prefix` when one is given.
    Compares and returns a plain JSON copy. Raises OccurrenceResolverError otherwise."""
    if not isinstance(after, dict):
        raise OccurrenceResolverError(
            f"{OccurrenceResolverError.reason_code}: the {name} occurrence resolver returned {type(after).__name__}, not the input dict"
        )
    plain_before = _plain(before, name=name)
    plain_after = _plain(after, name=name)
    changed = _changed_paths(_without_extension_keys(plain_before), _without_extension_keys(plain_after))
    if changed:
        raise OccurrenceResolverError(
            f"{OccurrenceResolverError.reason_code}: the {name} occurrence resolver changed {changed}; it may change only "
            + ", ".join(f"_runtime.{k}" for k in EXTENSION_RUNTIME_KEYS)
        )
    _check_untrusted_mark(plain_before, plain_after, name=name)
    seat = (plain_after.get("_runtime") or {}).get("agora_agent") if isinstance(plain_after.get("_runtime"), dict) else None
    seat_before = (plain_before.get("_runtime") or {}).get("agora_agent") if isinstance(plain_before.get("_runtime"), dict) else None
    if seat_prefix and seat is not None and seat != seat_before and not _is_prefixed_seat(seat, seat_prefix):
        raise OccurrenceResolverError(
            f"{OccurrenceResolverError.reason_code}: the {name} occurrence resolver wrote the seat {seat!r}; a seat it "
            f"writes is {seat_prefix!r} followed by a non-empty id without ':'"
        )
    return plain_after


#: One extension of the occurrence resolver: (name, resolver, applies, seat prefix). `applies(definition)` decides
#: whether it runs for this automation at all; the seat prefix (or None) is required on a seat it writes.
Extension = Tuple[str, Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]], Callable[[Dict[str, Any]], bool], Optional[str]]


def compose_occurrence_resolvers(
    workspaces: Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]],
    extensions: Sequence[Extension],
) -> Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]:
    """The runtime holds ONE resolver: the workspaces first, then each extension that applies to this automation, on
    the result, each held to the four-key rule and the fifth key's (`check_extension_answer`). No extension: the
    workspace resolver itself.
    An extension that does not apply is never called, so its failures stay with its own automations."""
    if not extensions:
        return workspaces

    def resolve(definition: Dict[str, Any], input_data: Dict[str, Any]) -> Dict[str, Any]:
        data = workspaces(definition, input_data)
        for name, extension, applies, seat_prefix in extensions:
            if not applies(copy.deepcopy(definition)):
                continue
            before = copy.deepcopy(data)
            data = check_extension_answer(before, extension(copy.deepcopy(definition), copy.deepcopy(data)), name=name, seat_prefix=seat_prefix)
        return data

    return resolve


def wire_occurrence_workspaces(
    runtime: Any,
    *,
    data_dir: Any,
    root_data_dir: Any,
    tenant_id: str,
    user_id: str,
    extensions: Sequence[Extension] = (),
) -> None:
    """Register the resolver on a freshly built runtime (every host build, like the email wiring): the workspace
    resolver, then the named `extensions` (a seam package's seat stamp) under the four-key rule.

    Fails loudly on a runtime without the hook: no automation may run on workspaces frozen at save
    time (a refused or lowered workspace would stay reachable)."""
    setter = getattr(runtime, "set_occurrence_input_resolver", None)
    if not callable(setter):
        raise RuntimeError(
            "This AbstractRuntime has no Runtime.set_occurrence_input_resolver: automations that use "
            "their owner's default workspaces cannot be resolved at each run. Upgrade abstractruntime."
        )
    workspaces = make_occurrence_input_resolver(data_dir=data_dir, root_data_dir=root_data_dir, tenant_id=tenant_id, user_id=user_id)
    setter(compose_occurrence_resolvers(workspaces, list(extensions)))


__all__ = [
    "DERIVED_KEYS",
    "EXTENSION_RUNTIME_KEYS",
    "OccurrenceResolverError",
    "UNTRUSTED_INPUT_KEY",
    "check_extension_answer",
    "compose_occurrence_resolvers",
    "FOLLOW_DEFAULT",
    "follows_default",
    "make_occurrence_input_resolver",
    "resolve_occurrence_input",
    "strip_derived",
    "wire_occurrence_workspaces",
]
