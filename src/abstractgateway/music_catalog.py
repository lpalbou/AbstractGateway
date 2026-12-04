"""Music through the Gateway: what the runtime's discovery reports, and how a refusal is answered.

NO LIST OF MUSIC BACKENDS OR MODELS LIVES HERE. AbstractMusic registers its
backends in AbstractCore's capability registry; AbstractRuntime's discovery
facade reports them (`registered_backends`), the providers they know
(`provider_details`, `providers` = usable now) and every model each declares
(`declared_models`: `backend_id`, `provider_id`, `model_id`, `remote`,
`downloaded`). This module only reads those fields. A plugin that registers a
backend or declares a model is listed and selectable without a Gateway release.

A refusal is typed BELOW: a failed child run, and a listing or selection
answer, carry `error_details` with `failure_kind` (`request_refused` /
`generation_failed`) and, when known, `named_by` (`request`, `host`,
`stored_route`). `music_refusal_status` turns that into the HTTP status. What
a request's names select (and which backends declare a model) is the
runtime's `resolve_capability_selection`, asked by the routes: no join of
names is made here.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional


def music_selector_key(value: Any) -> str:
    """The key that joins two identifiers THE RUNTIME reported (a provider record's `backend_id`,
    a `registered_backends` row, a `declared_models` row): the text, case folded; "" for none.

    Never used on a name a person typed: what such a name selects is decided below (the
    runtime's `resolve_capability_selection` asks AbstractCore's registry).
    """
    return value.strip().casefold() if isinstance(value, str) else ""


def _record_keys(record: Dict[str, Any]) -> List[str]:
    keys: List[str] = []
    for field in ("backend_id", "provider_id", "provider", "id"):
        key = music_selector_key(record.get(field))
        if key and key not in keys:
            keys.append(key)
    return keys


def annotate_music_provider_items(items: Iterable[Dict[str, Any]], payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One item per music backend, with what the runtime reports about it.

    - `usable`: the provider record's own flag, else whether the runtime lists
      it among the providers usable now (`providers`);
    - `models` / `downloaded_models`: its rows of `declared_models` (every model
      it declares; those with `downloaded: true`, present only when the runtime
      knows: never for a remote service);
    - `registered: true` and `backend_id` for every backend in
      `registered_backends`; one with no provider record gets its own item
      (`usable: false`), so a backend a plugin adds is listed, and selectable by
      name, before it can run here.
    """

    usable_now = {music_selector_key(v) for v in list(payload.get("providers") or []) if isinstance(v, str)} - {""}
    out: List[Dict[str, Any]] = [item for item in items if isinstance(item, dict)]
    for item in out:
        if not isinstance(item.get("usable"), bool):
            item["usable"] = any(key in usable_now for key in _record_keys(item))

    def item_for(backend_id: str, provider_id: str) -> Optional[Dict[str, Any]]:
        wanted = {music_selector_key(backend_id), music_selector_key(provider_id)} - {""}
        return next((item for item in out if wanted & set(_record_keys(item))), None)

    for row in list(payload.get("registered_backends") or []):
        if not isinstance(row, dict) or not str(row.get("backend_id") or "").strip():
            continue
        backend_id = str(row["backend_id"]).strip()
        name = str(row.get("name") or "").strip()
        item = item_for(backend_id, name)
        if item is None:
            item = {"id": name or backend_id, "label": name or backend_id, "provider": name or backend_id, "name": name or backend_id, "usable": False}
            out.append(item)
        item["backend_id"] = backend_id
        item["registered"] = True

    for row in list(payload.get("declared_models") or []):
        if not isinstance(row, dict) or not str(row.get("model_id") or "").strip():
            continue
        item = item_for(str(row.get("backend_id") or ""), str(row.get("provider_id") or ""))
        if item is None:
            continue
        model_id = str(row["model_id"]).strip()
        models = item.setdefault("models", [])
        if model_id not in models:
            models.append(model_id)
        if isinstance(row.get("downloaded"), bool):  # None: a remote service, or not known
            downloaded = item.setdefault("downloaded_models", [])
            if row["downloaded"] and model_id not in downloaded:
                downloaded.append(model_id)
    return out


def music_model_items(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One item per model the runtime's `list_music_models` lists in `declared_models` (every model the
    backend(s) declare, downloaded or not), in its order.

    Each item: `id` and `model_id` (the model id), `label`, `provider` (the backend's short name),
    `backend_id`, `downloaded` (true / false, or null for a remote service or when not known), `usable`
    (it can run here now), `remote`, and `download_size_bytes` (the size of the explicit download the
    plugin declares, `download.size_bytes`; null when it states none), as the row says; the model's own record (`models`: license,
    formats, capabilities ...) is kept under them when the model can run now.
    """

    records: Dict[tuple, Dict[str, Any]] = {}
    for record in payload["models"]:
        if isinstance(record, dict):
            model_id = record.get("model_id") or record.get("id")
            records[(music_selector_key(record.get("backend_id")), music_selector_key(model_id))] = record
    items: List[Dict[str, Any]] = []
    for row in payload["declared_models"]:
        model_id = str(row["model_id"]).strip()
        backend_id = str(row["backend_id"]).strip()
        item = dict(records.get((music_selector_key(backend_id), music_selector_key(model_id))) or {})
        item.update(
            id=model_id,
            model_id=model_id,
            label=str(item.get("label") or model_id),
            provider=str(row["provider_id"]),
            backend_id=backend_id,
            downloaded=row["downloaded"],
            usable=row.get("usable"),
            remote=row["remote"],
            download_size_bytes=(row["download"] or {}).get("size_bytes"),
        )
        items.append(item)
    return items


class MusicRequestRefused(Exception):
    """A music request the layers below refused, answered by the app's handler as `status_code` with
    `body`: `detail` (the sentence, without host paths) and the runtime's typed fields
    (`music_refusal_body`)."""

    def __init__(self, status_code: int, body: Dict[str, Any]) -> None:
        super().__init__(str(body.get("detail") or ""))
        self.status_code = int(status_code)
        self.body = body


# The typed fields of a refusal, as the runtime reports them (`capability_failure_details`); `code` only
# when the layer below gives one. Nothing is derived here but `request_refused` (the failure kind).
_REFUSAL_FIELDS = ("failure_kind", "named_by", "named_by_source", "capability", "code")


def music_refusal_body(error_details: Dict[str, Any], detail: str) -> Dict[str, Any]:
    """`{detail, request_refused: true, failure_kind, named_by, named_by_source, capability, code}`: the
    fields the runtime's record carries, never one it does not."""

    body: Dict[str, Any] = {"detail": detail, "request_refused": True}
    for field in _REFUSAL_FIELDS:
        value = error_details.get(field)
        if isinstance(value, str) and value.strip():
            body[field] = value
    return body


def music_refusal_status(error_details: Any) -> Optional[int]:
    """400 / 409 for a request the layers below refused, None for any other failure.

    409 when the refused value came from the host's settings or a stored route
    (`named_by` `host` / `stored_route`): the request itself named nothing wrong.
    """

    if not isinstance(error_details, dict) or error_details.get("failure_kind") != "request_refused":
        return None
    return 409 if error_details.get("named_by") in {"host", "stored_route"} else 400


__all__ = [
    "MusicRequestRefused",
    "annotate_music_provider_items",
    "music_refusal_body",
    "music_model_items",
    "music_refusal_status",
    "music_selector_key",
]
