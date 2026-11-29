# 1217 — On Windows the gateway binds its port exclusively

> Package: AbstractGateway (`cli.py` serve: the listening socket handed to uvicorn)
> Type: security hardening
> Status: proposed
> Created: 2026-11-29
> Priority: P2
> Labels: security, windows, local-terminal

## Summary

The gateway's listening socket comes from asyncio's `create_server`, through `uvicorn.Server` (`cli.py`
`_serve_with_host_controls`, ~l.599 and ~l.726). On Windows that sets neither `SO_REUSEADDR` nor
`SO_EXCLUSIVEADDRUSE`, so another account of the same computer may bind `127.0.0.1:P` over the gateway's
`0.0.0.0:P` and relay the local terminal proof (`POST /api/gateway/local-terminal/proof`) through another
loopback address, then receive the automatic admin sign-in that AbstractCode sends once the proof checks out.
Inferred by the security review of 2026-11-29, not reproduced: no Windows machine. macOS and Linux refuse that
bind. Until this lands, `docs/security.md` tells people on a computer shared by several Windows accounts to
prefer a personal sign-in.

Known limit of the same wave, noted here: the local gateway pointer's take-back (`gateway_pointer.py`) treats a
`data_dir` as gone when `Path(data_dir).expanduser().exists()` is false, so a dangling link, an unmounted volume
or a relative path count as gone and that pointer can be taken over by another gateway on this computer.

## Scope

Bind the socket ourselves with `SO_EXCLUSIVEADDRUSE` on Windows (as today elsewhere) and hand it to uvicorn
(`server.run(sockets=[sock])`), keeping the bound-port reading (`_bound_port`), the busy-port startup failure and
the restart / self-update relaunch as they are.

## Validation

A Windows CI job shows that a second process (the same account, and another account if the runner allows) cannot
bind the port while the gateway listens, and that the gateway still starts, restarts and self-updates.
