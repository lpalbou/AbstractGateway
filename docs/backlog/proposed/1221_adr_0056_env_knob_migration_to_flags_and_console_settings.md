# 1221 — ADR 0056 debt: the gateway's tuning env vars become flags and console settings

> Package: AbstractGateway (`security/gateway_security.py`, `env_registry.py`, `network_exposure.py`, `pointer` seam in console-tui)
> Type: configuration debt (framework ADR 0056, operator ruling 2026-12-30)
> Status: proposed
> Created: 2026-12-30
> Priority: P1 (incident-adjacent: the 2026-12-30 429 incident's knob is env-only)
> Labels: adr-0056, configuration, env-vars, security-knobs, console

## Summary

Framework ADR 0056 (root repo, `docs/adr/0056-configuration-is-flags-and-settings-env-vars-are-credentials.md`,
main @ 40967ef) rules that every tunable travels as a `--flag`, a settings file or a settings page; environment
variables carry credentials ONLY. Its Validation section names abstractgateway as the FIRST concrete target:
`ABSTRACTGATEWAY_MAX_CONCURRENCY` — the knob at the center of the 2026-12-30 429 incident, undiscoverable from
`--help` and invisible in the console — and its siblings in `security/gateway_security.py`
(`ABSTRACTGATEWAY_MAX_BODY_BYTES`, `..._MAX_SSE`, `..._LOCKOUT_AFTER`, `..._TRUST_PROXY`, …).

The real surface is larger: `rg -o "ABSTRACTGATEWAY_[A-Z_]+" src/ | sort -u` counts 124 distinct names today.
`env_registry.py` already classifies them (DEPLOYMENT / BEHAVIOR / credential) and records an intended
`console_path` for many (`security.lockout`, `limits`, …) — the inventory seam for this migration exists; the
flags and console pages do not.

## Scope

- Incident-adjacent first (the ADR's named target): the `gateway_security.py` knobs become `abstractgateway serve`
  flags with documented defaults AND console Network/Settings entries, shipped with the concurrency-limiter fix.
- Then the rest of `env_registry.py`'s BEHAVIOR/DEPLOYMENT entries, migrated on next touch of the code that reads
  them (the ADR's debt rule) — each gets a flag + its registered `console_path` surface; the env read stays one
  release as a deprecated alias that warns, then goes.
- Credentials stay: `ABSTRACTGATEWAY_AUTH_TOKEN` and other secrets are exactly what env vars are for.
- console-tui's `ABSTRACTGATEWAY_URL` legacy alias (resolution chain flag > env > pointer > default, `pointer.rs`,
  named in `--help`) is the same debt class on the Rust side: drop the env step on next touch of that chain.

## Validation (the ADR's own test)

`--help` (or the console settings page) names every tunable the process reads, and
`rg "os.environ|getenv" src/` returns only credential reads and deprecated-alias warnings. The env registry's
BEHAVIOR/DEPLOYMENT classes shrink to zero non-aliased entries.
