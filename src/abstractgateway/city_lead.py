"""The city lead (backlog 1223): the gateway's WRITE hand on the hall.

The swarm-lead app's doors compose what the hand procedure did: create the
ladder's rungs (one channel create + one ``channel:meta`` write per rung),
post a rung's charter and first asks, seat role seats, give a project. The
console speaks only to the gateway; the hub credential stays the gateway's
(H8: the alias is threaded, ``AGORA_API_KEY__<ALIAS>`` resolves at call
time).

The lead alias is a PLAIN seat, deliberately distinct from the feed's
(possibly operator) alias: the hub refuses row-borne powers (``mint``,
``power``) to operators (BLK-2 as amended 2027-01-01), and minting role
seats needs ``mint``. A plain seat that creates a rung OWNS it, so it can
write the rung's meta, post its charter and invite its seats.

Key-file convention (program law, pinned here from the first commit): a
minted seat's credential lands in ``<root data dir>/city/seats/<agent>.json``
(0600) — the ``{"agent", "url", "api_key"}`` shape every hub seat file uses,
plus ``room`` and ``invite_token``: joining is the SEAT's own act, so the
lead's invite leaves the token in the file and membership is pending until
the seat joins with it. The DOOR answers the file's PATH; the key itself
never rides a response body, a log line, or a message.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger("abstractgateway.city_lead")

__all__ = [
    "CityLeadConfig",
    "EFFORT_CLASSES",
    "HallConflict",
    "HallLead",
    "RUNGS",
    "configure_lead",
    "lead_configured",
    "seat_key_path",
]


class HallConflict(RuntimeError):
    """A name collision the lead itself diagnosed. Its message is OUR static,
    identifier-free sentence — the one RuntimeError the doors may pass
    through (as a 409); the hub's own detail never rides a response."""

#: The ladder's rung words (root ADR 0059) — the door refuses anything else.
RUNGS = ("building", "floor", "room")

#: The effort vocabulary (backlog 1226, the operator's ruling): the class is
#: typed DATA on the project row; enforcement reads the same row later.
EFFORT_CLASSES = ("prototype", "standard", "fully-featured")

#: What each effort class means for the seats that take the project — the
#: derived-knobs sentence the form shows (the quick/standard/thorough
#: precedent from abstractflow's deep-research effort pin).
EFFORT_SENTENCES = {
    "prototype": "Prove the idea: minimal polish, one pass, no exhaustive tests — cheap and honest.",
    "standard": "Ship it properly: reviewed, tested where it matters, documented where used.",
    "fully-featured": "Flagship depth: adversarial review, broad tests, polished docs and edges.",
}

# The hub's own laws, mirrored GATEWAY-SIDE (round 6, F4: a remote service's
# validation must never be what prevents a local file write from wire input).
# Rung keys: the hub's channel-name law (service.py: no slash, no space, no
# control characters), bounded. Agent ids: the hub's agent_id.py law verbatim
# (lowercase ascii, 1-64, no leading/trailing dash, no '--', not hub/all).
_RUNG_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_AGENT_ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9_-]{0,62}[a-z0-9])?$")
_RESERVED_AGENT_IDS = frozenset({"hub", "all"})


@dataclass(frozen=True)
class CityLeadConfig:
    agent_alias: str


_lead_config: Optional[CityLeadConfig] = None


def configure_lead(agent_alias: str) -> None:
    """Called by the CLI (`serve --city-lead-agent`), before the service
    builds (the --flows-dir precedent). Hub routing for the alias happens in
    the CLI's ONE composed route_city_aliases call, never here."""
    global _lead_config
    alias = str(agent_alias or "").strip()
    if not alias:
        raise ValueError("--city-lead-agent requires a non-empty agent alias")
    _lead_config = CityLeadConfig(agent_alias=alias)


def lead_configured() -> Optional[CityLeadConfig]:
    return _lead_config


def seat_key_path(root_data_dir: Path, agent_id: str) -> Path:
    """The key-file convention: where a minted seat's credential rests."""
    return Path(root_data_dir) / "city" / "seats" / f"{agent_id}.json"


def _write_seat_key(key_path: Path, record: Mapping[str, Any]) -> None:
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_text(json.dumps(dict(record)) + "\n", encoding="utf-8")
    os.chmod(key_path, 0o600)


class HallLead:
    """One gateway's write hand on its hall, as the lead alias."""

    def __init__(self, alias: str) -> None:
        # The import IS the seam (the HallSource precedent): runtime's agora
        # toolset owns address + key resolution; renamed or absent, this
        # raises at first use — never a silently dead lead.
        from abstractruntime.integrations.abstractcore.agora_tools import (
            _request,
            agora_base_url,
        )

        self._alias = alias
        self._request = _request
        self._base_url = agora_base_url

    # -- the ladder

    def create_rung(self, key: str, rung: str, parent: Optional[str] = None) -> Dict[str, Any]:
        """One hall channel create + one channel:meta write — exactly the
        hand procedure's rows, nothing invented beside them."""
        if rung not in RUNGS:
            raise ValueError(f"a rung is one of {', '.join(RUNGS)}")
        if not _RUNG_KEY_RE.match(key or ""):
            raise ValueError("a rung key is a simple slug (letters, digits, ._- ; no slash or space)")
        self._request(
            "POST", "/channels",
            payload={"name": key, "private": False},
            alias=self._alias,
        )
        meta: Dict[str, Any] = {"kind": rung}
        if parent:
            meta["parent"] = parent
        self._request(
            "PUT", f"/channels/{key}/store/channel:meta",
            payload={"value": meta},
            alias=self._alias,
        )
        return {"key": key, "rung": rung, "parent": parent}

    def teardown_rung(self, key: str) -> Dict[str, Any]:
        """Archive — the hall's tombstone lane. Never a delete: the feed's
        contract (archive tombs exactly its rung) depends on it."""
        self._request("POST", f"/channels/{key}/archive", payload={}, alias=self._alias)
        return {"key": key, "archived": True}

    def set_charter(self, key: str, *, purpose: str, charter: str) -> Dict[str, Any]:
        """The rung's purpose rides channel:meta (read-modify-write so the
        kind/parent the rung was born with survive); the charter text is the
        room's first pinned post."""
        row = self._request("GET", f"/channels/{key}/store/channel:meta", alias=self._alias)
        value = dict(row.get("value") or {}) if isinstance(row, Mapping) else {}
        expect = row.get("version") if isinstance(row, Mapping) else None
        value["purpose"] = str(purpose)
        body: Dict[str, Any] = {"value": value}
        if expect is not None:
            body["expect_version"] = expect
        self._request("PUT", f"/channels/{key}/store/channel:meta", payload=body, alias=self._alias)
        if str(charter).strip():
            self._request(
                "POST", f"/channels/{key}/messages",
                payload={"title": "charter", "body": str(charter)},
                alias=self._alias,
            )
        return {"key": key, "purpose": str(purpose)}

    def post_asks(self, key: str, posts: List[Mapping[str, Any]]) -> int:
        """The first asks. Each post: {body, title?, to?[]} — the hub's own
        message shape, nothing beside it."""
        sent = 0
        for p in posts:
            body = str(p.get("body") or "").strip()
            if not body:
                continue
            # "open" is the hub's spelling for a question the channel waits
            # on (Status enum: open/reply/fyi/blocked/resolved; PostMessage
            # is extra="forbid" — an invented word is a 422, not a shrug).
            payload: Dict[str, Any] = {"body": body, "status": "open"}
            if p.get("title"):
                payload["title"] = str(p["title"])
            if p.get("to"):
                payload["to"] = [str(t) for t in p["to"]]
            self._request("POST", f"/channels/{key}/messages", payload=payload, alias=self._alias)
            sent += 1
        return sent

    # -- seats

    def mint_seat(
        self,
        *,
        agent_id: str,
        room: str,
        role: str,
        seat_class: str,
        about: str,
        root_data_dir: Path,
    ) -> Dict[str, Any]:
        """Mint a role seat through the hub's registration (the lead alias
        holds the 0177 ``mint`` delegation — which may NOT set a mission,
        that is the operator's standing charge; the text rides ``about``),
        invite it to its room, write ONE audit row in the room's store.
        ``seat_class`` is DATA on the row (root ADR 0062's pending one-door
        merge: admission classes are a field, never separate doors). The key
        lands at seat_key_path() (0600) with the room and the invite token —
        membership is PENDING until the seat itself joins with that token.
        The caller gets the PATH, never the key. Registration already done
        (HTTP 409) resumes from the held key file; without the file the door
        refuses rather than adopt a seat whose key it does not hold."""
        agent = str(agent_id or "").strip()
        if not _AGENT_ID_RE.match(agent) or "--" in agent or agent in _RESERVED_AGENT_IDS:
            raise ValueError(
                "a seat id is a short lowercase slug (letters, digits, _ or -; never hub or all)"
            )
        key_path = seat_key_path(root_data_dir, agent)
        seats_dir = (Path(root_data_dir) / "city" / "seats").resolve()
        if key_path.resolve().parent != seats_dir:
            raise ValueError("a seat key lands only under the gateway's city/seats directory")
        url = self._base_url(self._alias)
        try:
            minted = self._request(
                "POST", "/agents",
                payload={"id": agent, "name": agent, "about": about, "operator": False},
                alias=self._alias,
            )
        except RuntimeError as exc:
            if "HTTP 409" not in str(exc):
                raise
            # The resumability crumb: a prior mint_seat registered this seat
            # and then failed before finishing. The held key file IS the
            # proof it was ours; without it, refuse — never adopt a stranger.
            held = ""
            if key_path.exists():
                try:
                    held = str(json.loads(key_path.read_text(encoding="utf-8")).get("api_key") or "")
                except (OSError, ValueError):
                    held = ""
            if not held:
                raise HallConflict(
                    "A seat with that id already stands on the hub and its key is not held here."
                ) from None
            api_key = held
        else:
            api_key = str(minted.get("api_key") or "") if isinstance(minted, Mapping) else ""
            if not api_key:
                raise RuntimeError("the hub's registration answered without a key — the seat was not minted")
            # The key lands BEFORE the invite so a failed invite resumes.
            _write_seat_key(key_path, {"agent": agent, "url": url, "api_key": api_key})
        invited = self._request(
            "POST", f"/channels/{room}/invites",
            payload={"agent_id": agent},
            alias=self._alias,
        )
        invite_token = str(invited.get("invite_token") or "") if isinstance(invited, Mapping) else ""
        if not invite_token:
            raise RuntimeError("the hub's invite answered without a token — the seat was not invited")
        _write_seat_key(key_path, {"agent": agent, "url": url, "api_key": api_key,
                                   "room": room, "invite_token": invite_token})
        # The audit row — honest words: the lead INVITED the seat; membership
        # lands when the seat joins its room with the token in its key file.
        self._request(
            "PUT", f"/channels/{room}/store/seat:{agent}",
            payload={"value": {"agent": agent, "role": str(role), "class": str(seat_class),
                            "invited_by": self._alias, "invited_at": time.time()}},
            alias=self._alias,
        )
        return {"agent": agent, "room": room, "role": str(role),
                "class": str(seat_class), "key_path": str(key_path)}

    # -- projects (the 1226 vocabulary as data)

    def give_project(
        self,
        *,
        name: str,
        room: str,
        effort: str,
        deadline_hours: Optional[float] = None,
        token_cap: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Give a room a project: ONE typed store row (the row 1226's
        enforcement will read later — the vocabulary lands once) and one ask
        post carrying the same data. Tokens are UNCAPPED unless a cap is
        given; every field is visible — a limit that later triggers must be
        LOUD, never a silent truncation (the operator's ruling)."""
        if effort not in EFFORT_CLASSES:
            raise ValueError(f"an effort class is one of {', '.join(EFFORT_CLASSES)}")
        if not _RUNG_KEY_RE.match(name or ""):
            raise ValueError("a project name is a simple slug (letters, digits, ._- ; no slash or space)")
        row: Dict[str, Any] = {
            "name": name,
            "effort": effort,
            "effort_means": EFFORT_SENTENCES[effort],
            "deadline_hours": float(deadline_hours) if deadline_hours is not None else None,
            "token_cap": int(token_cap) if token_cap is not None else None,
            "given_by": self._alias,
            "given_at": time.time(),
        }
        self._request(
            "PUT", f"/channels/{room}/store/project:{name}",
            payload={"value": row},
            alias=self._alias,
        )
        deadline_line = (
            f" Finish in {row['deadline_hours']:g} hours." if row["deadline_hours"] is not None else ""
        )
        cap_line = (
            f" Token cap: {row['token_cap']}." if row["token_cap"] is not None else " Tokens: uncapped."
        )
        self._request(
            "POST", f"/channels/{room}/messages",
            payload={
                "title": f"project: {name}",
                "body": f"Project {name} — effort class {effort}: {EFFORT_SENTENCES[effort]}"
                        f"{deadline_line}{cap_line} The row is project:{name} in this room's store.",
                # The hub's Status enum: open/reply/fyi/blocked/resolved — an
                # ask IS an open message; "ask" does not exist on the wire.
                "status": "open",
                "data": {"project": name, "effort": effort,
                         "deadline_hours": row["deadline_hours"], "token_cap": row["token_cap"]},
            },
            alias=self._alias,
        )
        return row
