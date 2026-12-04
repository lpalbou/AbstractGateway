# 1219 — No host path in ledger answers; typed bodies for the music route's own 400s

> Package: AbstractGateway (`routes/gateway.py`: ledger, history bundle, ledger stream, music route)
> Type: privacy hardening / API consistency
> Status: proposed
> Created: 2026-12-04
> Priority: P2
> Labels: errors, paths, ledger, music

## Summary

0.27.0 applies one rule to error text from the layers below (`public_text.py`: no absolute host path, no
credential) on the music routes' answers and on the run record (`GET /runs/{run_id}`: `error`,
`error_details.message`). The same sentence is still served whole by the ledger reads: a flow run refused because
the weights are missing shows `... no complete snapshot in /Users/<user>/.../hub/...` in
`GET /runs/{run_id}/ledger`, `GET /runs/{run_id}/history_bundle` and the ledger stream
(`/runs/{run_id}/ledger/stream`), and Stable Audio 3's partial-weights sentence likewise. Run records also carry
`workspace_root` and allowed paths in `output` / `input_data` (a separate, older exposure to classify: admins may
need them).

Two of the music route's own 400s are a bare `{"detail": ...}` while every refusal from below carries
`request_refused`, `failure_kind`, `named_by`, `named_by_source`: an `extra` key that repeats a request field, and a
music backend name sent in the runtime's text `provider` field.

Evidence: `untracked/music-stack/scratch/adversary/out10_g12.txt` (reviewer pass 10, 2026-12-04), sections A and B.

## Scope

- Apply `public_text.public_text` to the error text of ledger records where they are served (ledger page, history
  bundle, ledger stream), at the serving layer, keeping the stored ledger whole (the log and admins keep the full
  text); decide with the operator whether `workspace_root` stays for non-admins.
- Give the gateway's own music 400s a typed body in the same shape (`request_refused: true`,
  `failure_kind: "request_refused"`, `named_by: "request"`, `named_by_source`: the field), keeping `detail`.

## Validation

The pass-10 probe finds no absolute path in any of those answers for the missing-weights and partial-weights runs,
and each music 400 carries the typed fields; a test per surface goes red when the rule is removed.
