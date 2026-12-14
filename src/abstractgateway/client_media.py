"""A run's media come from uploaded attachments only, never from a path a client sends.

AbstractRuntime hands a model call's media to AbstractCore as given: an item that is a STRING is treated as a local file
path and read (`effect_handlers._resolve_llm_call_media`). Up to AbstractGateway 0.30.0 a signed-in account could put a
path of the gateway's machine (`/etc/hosts`, `~/.ssh/id_rsa`, anything the gateway's operating-system user can read)
into a run's inputs, and AbstractAgent and the VisualFlow LLM node passed it to the model. Every place the gateway, the
agent adapter and the VisualFlow nodes read media from a run's inputs:

- `attachments`, `media` (lifted into `context.attachments` by `/runs/start`);
- `context.attachments`, `context.media`;
- `context.messages[].attachments`, `context.messages[].media`.

An item there must be an uploaded attachment's reference (`{"$artifact": "<id>", ...}` or `{"artifact_id": "<id>",
...}`) carrying only the descriptive keys of `ATTACHMENT_REF_KEYS`, as every client the framework ships sends: `POST /attachments/upload` stores the bytes, `POST
/attachments/ingest` stores a file of the caller's own workspace. Anything else (a path, a `file://` URL, `~`, a relative
path, a dict without an artifact id) is refused with `ClientMediaRefused`, a sentence a person can act on.

Called where every gateway start passes (`hosts/bundle_host.start_run`), at the routes that take a client's inputs
(`/runs/start`, `/runs/schedule`, the entity summon, an automation's target on create and on revise), and at each
automation occurrence's admission (the gateway's occurrence resolver), so a definition stored before this rule fails its
next occurrence with the sentence instead of reading the file. Host code that hands a model a file it produced itself (a
visit's images inside the entity's workspace, a tool's captures) does not pass through these doors.
"""

from __future__ import annotations

from typing import Any, Iterator, List, Mapping, Tuple

MEDIA_REFUSAL = (
    "media must be an uploaded attachment: upload the file (POST /api/gateway/attachments/upload), or ingest it from "
    "your workspace (POST /api/gateway/attachments/ingest), and send its reference ({\"$artifact\": \"<id>\"})"
)
_MEDIA_KEYS = ("attachments", "media")


class ClientMediaRefused(ValueError):
    """A media item that is not an uploaded attachment's reference."""

    reason_code = "media_not_an_attachment"

    def __init__(self, where: str) -> None:
        super().__init__(f"{MEDIA_REFUSAL} (refused at {where})")
        self.where = where

    def detail(self) -> dict:
        return {"reason_code": self.reason_code, "message": str(self), "field": self.where}


#: The keys an uploaded attachment's reference may carry besides its id: what the gateway's upload and ingest routes
#: answer (`_canonical_artifact_ref`: content_type, modality, run_id, filename, source_path (a label), sha256, target),
#: what the framework's clients add (last_modified, mime_type, size), and the Telegram bridge's own refs (kind,
#: size_bytes, telegram). A key that names a file or carries content (`file_path`, `filePath`, `path`, `url`,
#: `content`, ...) or any other key is refused: AbstractRuntime's model client reads a `file_path` or `content` it
#: finds beside an id INSTEAD of the artifact.
ATTACHMENT_REF_KEYS = frozenset({
    "$artifact", "artifact_id", "run_id", "artifact_run_id", "filename", "name", "content_type", "mime_type", "mime",
    "modality", "type", "kind", "size", "size_bytes", "sha256", "source_path", "target", "last_modified", "telegram",
})


def _is_attachment_ref(item: Any) -> bool:
    """An uploaded attachment's reference: a dict with an artifact id and no key outside `ATTACHMENT_REF_KEYS`."""
    if not isinstance(item, Mapping):
        return False
    if any(str(k) not in ATTACHMENT_REF_KEYS for k in item.keys()):
        return False
    for key in ("$artifact", "artifact_id"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return True
    return False


def rebuild_attachment_ref(item: Mapping[str, Any]) -> dict:
    """A fresh reference built from the item's id and its allowed descriptive keys only (call after the check)."""
    import copy

    out = {str(k): copy.deepcopy(v) for k, v in item.items() if str(k) in ATTACHMENT_REF_KEYS}
    aid = str(item.get("$artifact") or item.get("artifact_id") or "").strip()
    out["$artifact"] = aid
    out["artifact_id"] = aid
    return out


def _media_places(input_data: Mapping[str, Any]) -> Iterator[Tuple[str, Any]]:
    for key in _MEDIA_KEYS:
        if key in input_data:
            yield key, input_data.get(key)
    ctx = input_data.get("context")
    if isinstance(ctx, Mapping):
        for key in _MEDIA_KEYS:
            if key in ctx:
                yield f"context.{key}", ctx.get(key)
        messages = ctx.get("messages")
        if isinstance(messages, list):
            for i, message in enumerate(messages):
                if isinstance(message, Mapping):
                    for key in _MEDIA_KEYS:
                        if key in message:
                            yield f"context.messages[{i}].{key}", message.get(key)


def client_media_problems(input_data: Any) -> List[str]:
    """Where `input_data` carries a media item that is not an uploaded attachment's reference (empty when none)."""
    if not isinstance(input_data, Mapping):
        return []
    out: List[str] = []
    for where, raw in _media_places(input_data):
        if raw is None:
            continue
        items = list(raw) if isinstance(raw, (list, tuple)) else [raw]
        for j, item in enumerate(items):
            if item is None or (isinstance(item, str) and not item.strip()):
                continue
            if not _is_attachment_ref(item):
                out.append(f"{where}[{j}]" if isinstance(raw, (list, tuple)) else where)
    return out


def refuse_media_paths_anywhere(payload: Any, *, where: str = "payload") -> None:
    """Raise `ClientMediaRefused` for any item, under ANY `media` or `attachments` key at any depth of `payload`, that is
    not an uploaded attachment's reference. For a resume payload: a client that answers a wait for tool results (a
    delegated tool job) could otherwise declare `output.media` paths that the agent folds into its next model call."""
    def walk(node: Any, path: str) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                here = f"{path}.{key}"
                if key in _MEDIA_KEYS and value is not None:
                    items = list(value) if isinstance(value, (list, tuple)) else [value]
                    for j, item in enumerate(items):
                        if item is None or (isinstance(item, str) and not item.strip()):
                            continue
                        if not _is_attachment_ref(item):
                            raise ClientMediaRefused(f"{here}[{j}]")
                walk(value, here)
        elif isinstance(node, list):
            for j, item in enumerate(node):
                walk(item, f"{path}[{j}]")

    walk(payload, where)


def refuse_client_media_paths(input_data: Any) -> None:
    """Raise `ClientMediaRefused` naming the first media item that is not an uploaded attachment's reference."""
    problems = client_media_problems(input_data)
    if problems:
        raise ClientMediaRefused(problems[0])


def sanitize_client_media(input_data: Any) -> Any:
    """Check every media place of `input_data` (ClientMediaRefused for a bad item), then REBUILD each item from its id
    and its allowed keys, in place: nothing a caller put in an item travels on but what the list names."""
    if not isinstance(input_data, dict):
        return input_data
    refuse_client_media_paths(input_data)

    def rebuilt(raw: Any) -> Any:
        if isinstance(raw, (list, tuple)):
            return [rebuild_attachment_ref(i) if isinstance(i, Mapping) else i for i in raw]
        return rebuild_attachment_ref(raw) if isinstance(raw, Mapping) else raw

    for key in _MEDIA_KEYS:
        if key in input_data and input_data[key] is not None:
            input_data[key] = rebuilt(input_data[key])
    ctx = input_data.get("context")
    if isinstance(ctx, dict):
        ctx = dict(ctx)
        for key in _MEDIA_KEYS:
            if key in ctx and ctx[key] is not None:
                ctx[key] = rebuilt(ctx[key])
        messages = ctx.get("messages")
        if isinstance(messages, list):
            new_messages = []
            for message in messages:
                if isinstance(message, dict):
                    message = dict(message)
                    for key in _MEDIA_KEYS:
                        if key in message and message[key] is not None:
                            message[key] = rebuilt(message[key])
                new_messages.append(message)
            ctx["messages"] = new_messages
        input_data["context"] = ctx
    return input_data


__all__ = [
    "ATTACHMENT_REF_KEYS",
    "ClientMediaRefused",
    "MEDIA_REFUSAL",
    "client_media_problems",
    "rebuild_attachment_ref",
    "refuse_client_media_paths",
    "refuse_media_paths_anywhere",
    "sanitize_client_media",
]
