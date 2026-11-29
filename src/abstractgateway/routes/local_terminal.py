"""`POST /api/gateway/local-terminal/proof`: the gateway proves it holds this computer's terminal sign-in.

AbstractCode sends the token of `<data dir>/auth/local-terminal.json` only after this answer
checks out: a program of another OS account listening on the pointer's port while the gateway
is down would otherwise receive the admin token.

    POST /api/gateway/local-terminal/proof   {"nonce": "<43 chars: 32 random bytes, base64url, no padding>"}
    200 {"proof": "<hex HMAC-SHA256(key = token, "abstractgateway.local-terminal.v1\\n" + url + "\\n" + nonce)>"}

- No sign-in (security middleware `_public_auth_path`); answered only to a request that comes
  straight from this computer (`GatewaySecurityMiddleware._direct_from_this_machine`, the rule
  that accepts the token itself). Anything else, and a gateway holding no written local
  credential, gets 404 `{"detail": "Not Found"}`, FastAPI's answer for an unknown route: the
  route reveals nothing. Only then is the body read: anything but exactly `{"nonce": <43
  base64url characters that decode to 32 bytes>}` (at most 1 KiB) is 400.
- Cheap: memory only (local_terminal.proof), no file read, no log line of its own, no audit
  line (the middleware skips this path).
"""

from __future__ import annotations

import base64
import json
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import local_terminal
from ..security.gateway_security import LOCAL_TERMINAL_PROOF_PATH, GatewaySecurityMiddleware

router = APIRouter(prefix="/gateway", tags=["local-terminal"])

PROOF_PATH = LOCAL_TERMINAL_PROOF_PATH
NONCE_CHARS = 43  # 32 bytes, base64url without padding
MAX_BODY_BYTES = 1024
_B64URL = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def _nonce(body: bytes) -> Optional[str]:
    if len(body) > MAX_BODY_BYTES:
        return None
    try:
        doc: Any = json.loads(body)
    except ValueError:
        return None
    if not isinstance(doc, dict) or set(doc) != {"nonce"}:
        return None
    nonce = doc["nonce"]
    if not isinstance(nonce, str) or len(nonce) != NONCE_CHARS or not set(nonce) <= _B64URL:
        return None
    raw = base64.urlsafe_b64decode(nonce + "=")
    if len(raw) != 32 or base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") != nonce:
        return None  # 43 characters whose last one carries bits 32 bytes cannot have
    return nonce


@router.post("/local-terminal/proof", include_in_schema=False)
async def local_terminal_proof(request: Request) -> JSONResponse:
    if not GatewaySecurityMiddleware._direct_from_this_machine(request.scope) or not local_terminal.holds():
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    nonce = _nonce(await request.body())
    if nonce is None:
        return JSONResponse(status_code=400, content={"detail": 'The body is {"nonce": "<43 characters: 32 random bytes, base64url without padding>"}.'})
    answer = local_terminal.proof(nonce)
    if answer is None:  # the gateway stopping between the two lines
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    return JSONResponse(content={"proof": answer})
